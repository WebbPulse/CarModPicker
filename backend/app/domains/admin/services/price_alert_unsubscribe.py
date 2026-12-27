"""Price alert unsubscribe tokens: minted with the shared token, read with a legacy fallback.

New links carry a `webbpulse.email_unsubscribe` token: signed with `SECRET_KEY` under the
estate-wide `webbpulse:unsubscribe` audience, with the watcher's user id as the subject and
`price-alert:<alert id>` as the list. No session or access token carries that audience, so the
two cannot stand in for each other whatever claims they hold.

Links mailed before this change carry the CAR-56 token instead: the same key, the
`carmodpicker:price-alert-unsubscribe` audience, the alert id as `sub` and a `purpose` claim.
Those links are still in inboxes and are honoured by `read_legacy_alert_id` until their own
30 day expiry passes. Once 30 days have passed since this change reached production, no legacy
token can verify any more, and the fallback, `decode_access_token` and `create_access_token`
can be deleted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Protocol
from uuid import UUID

from webbpulse.email_unsubscribe import (
    UnsubscribeTokenInvalid,
    mint_unsubscribe_token,
    read_unsubscribe_token,
)
from webbpulse.security import InvalidToken

from app.common.api.dependencies.auth import decode_access_token
from app.common.core.config import settings

UNSUBSCRIBE_TOKEN_LIFETIME: Final = timedelta(days=30)
"""How long one unsubscribe link is honoured."""

LIST_ID_PREFIX: Final = "price-alert:"
"""The prefix of every price alert list id; the alert's id follows it."""

LEGACY_UNSUBSCRIBE_PURPOSE: Final = "price_alert_unsubscribe"
"""The `purpose` claim every pre-library unsubscribe token carries."""


class UnsubscribableAlert(Protocol):
    """The alert an unsubscribe link removes its watcher from."""

    @property
    def id(self) -> UUID | str:
        """The alert's id, carried in the list id."""
        ...

    @property
    def user_id(self) -> UUID | str:
        """The watcher's user id, carried as the token's subject."""
        ...


@dataclass(frozen=True)
class AlertUnsubscribeGrant:
    """What one verified unsubscribe token lets its bearer do.

    Attributes:
        alert_id: The alert the token names.
        owner_id: The watcher the shared token was minted for, whom the alert must belong to,
            or None for a legacy token, which carries no watcher.
    """

    alert_id: UUID
    owner_id: UUID | None


def list_id_for(alert_id: UUID | str) -> str:
    """The unsubscribe list id for one alert.

    Args:
        alert_id: The alert the link deactivates.

    Returns:
        `price-alert:` followed by the alert id.
    """
    return f"{LIST_ID_PREFIX}{alert_id}"


def mint_alert_unsubscribe_token(alert: UnsubscribableAlert) -> str:
    """Sign a 30 day unsubscribe token for one alert's watcher.

    Args:
        alert: The alert the link deactivates.

    Returns:
        The signed token, safe to place in a URL query once quoted.
    """
    return mint_unsubscribe_token(
        str(alert.user_id),
        list_id_for(alert.id),
        secret=settings.SECRET_KEY,
        ttl=UNSUBSCRIBE_TOKEN_LIFETIME,
    )


def read_alert_unsubscribe_token(token: str) -> AlertUnsubscribeGrant:
    """Verify an unsubscribe token from either generation and return what it grants.

    A token the shared reader refuses as invalid, which is what a legacy token always is since
    it lacks the shared audience, is retried as a legacy token. An expired shared token is not
    retried: it verified, and its expiry is the answer.

    Args:
        token: The token from the link.

    Returns:
        The alert to deactivate and, for a shared token, the watcher who must own it.

    Raises:
        webbpulse.security.ExpiredToken: The token verified but has expired.
        webbpulse.security.InvalidToken: Neither reader trusts the token, or it names no alert
            or no watcher.
    """
    try:
        grant = read_unsubscribe_token(token, secret=settings.SECRET_KEY)
    except UnsubscribeTokenInvalid:
        return AlertUnsubscribeGrant(alert_id=read_legacy_alert_id(token), owner_id=None)
    if not grant.list_id.startswith(LIST_ID_PREFIX):
        msg = "The unsubscribe link is not valid."
        raise InvalidToken(msg)
    return AlertUnsubscribeGrant(
        alert_id=_parse_id(grant.list_id.removeprefix(LIST_ID_PREFIX)),
        owner_id=_parse_id(grant.subject),
    )


def read_legacy_alert_id(token: str) -> UUID:
    """Verify a pre-library unsubscribe token and return the alert it names.

    Args:
        token: The token from a link mailed before the shared token.

    Returns:
        The id of the alert to deactivate.

    Raises:
        webbpulse.security.ExpiredToken: The token verified but has expired.
        webbpulse.security.InvalidToken: The token does not verify, carries another purpose or
            names no alert.
    """
    claims = decode_access_token(token)
    subject = claims.get("sub")
    if claims.get("purpose") != LEGACY_UNSUBSCRIBE_PURPOSE or not isinstance(subject, str):
        msg = "The unsubscribe link is not valid."
        raise InvalidToken(msg)
    return _parse_id(subject)


def _parse_id(value: str) -> UUID:
    """Parse an alert or user id carried in a token.

    Args:
        value: The claimed id.

    Returns:
        The parsed id.

    Raises:
        webbpulse.security.InvalidToken: The value is not a UUID.
    """
    try:
        return UUID(value)
    except ValueError as exc:
        msg = "The unsubscribe link is not valid."
        raise InvalidToken(msg) from exc
