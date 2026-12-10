"""Price alert unsubscribe tokens: the shared token, and the legacy fallback for links already mailed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from webbpulse.email_unsubscribe import mint_unsubscribe_token
from webbpulse.security import ExpiredToken, InvalidToken

from app.common.api.dependencies.auth import create_access_token, decode_access_token
from app.common.core.config import settings
from app.domains.admin.services.price_alert_unsubscribe import (
    AlertUnsubscribeGrant,
    mint_alert_unsubscribe_token,
    read_alert_unsubscribe_token,
)


@dataclass(frozen=True)
class Alert:
    """An alert with the two ids a token carries."""

    id: UUID
    user_id: UUID


def _legacy(alert_id: str, *, purpose: str = "price_alert_unsubscribe", days: int = 30) -> str:
    """A token shaped like the links mailed before the shared token."""
    return create_access_token({"sub": alert_id, "purpose": purpose}, expires_delta=timedelta(days=days))


def test_a_minted_token_reads_back_to_its_alert_and_owner() -> None:
    """The shared token round-trips to the alert it was minted for and that alert's watcher."""
    alert = Alert(uuid4(), uuid4())

    assert read_alert_unsubscribe_token(mint_alert_unsubscribe_token(alert)) == AlertUnsubscribeGrant(
        alert_id=alert.id, owner_id=alert.user_id
    )


def test_a_legacy_token_is_still_honoured() -> None:
    """A link mailed before PLAT-208 still names its alert until it expires, with no owner."""
    alert_id = uuid4()

    assert read_alert_unsubscribe_token(_legacy(str(alert_id))) == AlertUnsubscribeGrant(
        alert_id=alert_id, owner_id=None
    )


def test_a_shared_token_with_a_malformed_subject_is_refused() -> None:
    """A subject that is not a user id is invalid rather than a server error."""
    token = mint_unsubscribe_token(
        "someone", f"price-alert:{uuid4()}", secret=settings.SECRET_KEY, ttl=timedelta(days=1)
    )

    with pytest.raises(InvalidToken):
        read_alert_unsubscribe_token(token)


def test_a_legacy_token_with_another_purpose_is_refused() -> None:
    """The fallback keeps the legacy purpose check."""
    with pytest.raises(InvalidToken):
        read_alert_unsubscribe_token(_legacy(str(uuid4()), purpose="verify_email"))


def test_an_expired_legacy_token_is_refused() -> None:
    """The grace window ends with each legacy link's own expiry."""
    with pytest.raises(ExpiredToken):
        read_alert_unsubscribe_token(_legacy(str(uuid4()), days=-1))


def test_an_expired_shared_token_is_not_retried_as_legacy() -> None:
    """An expired shared token is refused as expired."""
    token = mint_unsubscribe_token(
        str(uuid4()),
        f"price-alert:{uuid4()}",
        secret=settings.SECRET_KEY,
        ttl=timedelta(days=1),
        now=datetime.now(UTC) - timedelta(days=2),
    )

    with pytest.raises(ExpiredToken):
        read_alert_unsubscribe_token(token)


def test_a_shared_token_for_another_list_is_refused() -> None:
    """Only a `price-alert:` list names an alert."""
    token = mint_unsubscribe_token(str(uuid4()), "newsletter", secret=settings.SECRET_KEY, ttl=timedelta(days=1))

    with pytest.raises(InvalidToken):
        read_alert_unsubscribe_token(token)


def test_a_shared_token_with_a_malformed_alert_id_is_refused() -> None:
    """A list id whose alert part is not a UUID is invalid rather than a server error."""
    token = mint_unsubscribe_token(
        str(uuid4()), "price-alert:not-a-uuid", secret=settings.SECRET_KEY, ttl=timedelta(days=1)
    )

    with pytest.raises(InvalidToken):
        read_alert_unsubscribe_token(token)


def test_a_shared_token_signed_with_another_key_is_refused() -> None:
    """A forged shared token fails both readers."""
    token = mint_unsubscribe_token(
        str(uuid4()), f"price-alert:{uuid4()}", secret="another-key-entirely-not-real", ttl=timedelta(days=1)
    )

    with pytest.raises(InvalidToken):
        read_alert_unsubscribe_token(token)


def test_a_shared_token_is_not_a_legacy_token() -> None:
    """The legacy decoder refuses the shared token, so the two audiences stay apart."""
    token = mint_alert_unsubscribe_token(Alert(uuid4(), uuid4()))

    with pytest.raises(InvalidToken):
        decode_access_token(token)
