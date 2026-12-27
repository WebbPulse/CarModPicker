"""Tests for the price drop alert evaluator.

Covers threshold, cooldown, cross user isolation, send failure and exception safe iteration.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.common.api.services.part_listing_service import create_or_update_listing_and_price
from app.common.db.dynamo.catalog import Part as DBPart
from app.common.db.dynamo.catalog import PartListingRepository
from app.common.db.dynamo.catalog import Retailer as DBRetailer
from app.common.db.dynamo.part_price_alerts import PartPriceAlert as DBPartPriceAlert
from app.common.db.dynamo.part_price_alerts import PartPriceAlertRepository
from app.common.db.dynamo.users import User, UserRepository
from app.domains.admin.services.part_price_alert_service import (
    create_or_update_alert,
    deactivate_alert,
    evaluate_alerts_for_listing,
    update_alert,
)
from tests.conftest import get_default_category_id, save_catalog


def _make_user(db: Any, suffix: str) -> User:
    """Create a test user with a unique username/email."""
    u = User(
        username=f"alert_user_{suffix}_{os.getpid()}_{uuid.uuid4().hex[:8]}",
        email=f"alert_user_{suffix}_{os.getpid()}_{uuid.uuid4().hex[:8]}@example.com",
        email_verified=True,
        disabled=False,
    )
    return UserRepository().create_user(u)


def _make_part(db: Any, owner: User, *, name: str = "Brake Disc") -> DBPart:
    """Create a universal part owned by the given user."""
    part = DBPart(
        name=f"{name}_{uuid.uuid4().hex[:8]}",
        category_id=get_default_category_id(db),
        user_id=owner.id,
        is_universal=True,
    )
    part = save_catalog(part)
    return part


def _make_retailer(db: Any, slug: str = "shop") -> DBRetailer:
    """Create an active retailer with a unique name and domain."""
    r = DBRetailer(
        name=f"retailer_{slug}_{uuid.uuid4().hex[:8]}",
        domain=f"{slug}-{uuid.uuid4().hex[:8]}.example.com",
        base_url=f"https://{slug}.example.com",
        is_active=True,
    )
    r = save_catalog(r)
    return r


def _make_alert(
    db: Any,
    user: User,
    part: DBPart,
    threshold_cents: int,
    *,
    last_fired_at: datetime | None = None,
    active: bool = True,
    armed_at: datetime | None = None,
) -> DBPartPriceAlert:
    """Create a price alert for a user on a part at the given threshold."""
    return PartPriceAlertRepository().create(
        DBPartPriceAlert(
            user_id=user.id,
            part_id=part.id,
            threshold_cents=threshold_cents,
            active=active,
            last_fired_at=last_fired_at,
            armed_at=armed_at,
        )
    )


def _reload(alert: DBPartPriceAlert) -> DBPartPriceAlert:
    """Read an alert back from the repository."""
    return PartPriceAlertRepository().get_or_raise(alert.id)


def _stub_email_send(*, return_value: bool = True) -> tuple[Any, list[dict[str, Any]]]:
    """Build an email send stub and the list recording every call it receives."""
    calls: list[dict[str, Any]] = []

    def stub(to_email: str, part: Any, retailer: Any, price_cents: int, alert: Any) -> bool:
        """Record the call and return the configured result."""
        calls.append(
            {
                "to_email": to_email,
                "part_id": part.id,
                "retailer_id": retailer.id,
                "price_cents": price_cents,
                "alert_id": alert.id,
            }
        )
        return return_value

    return stub, calls


def test_below_threshold_fires_email_and_updates_last_fired_at(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A price under the threshold sends mail and stamps the fire time."""
    user = _make_user(db_session, "below")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=10_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    observed_at = datetime.now(UTC)
    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=observed_at,
    )

    assert len(calls) == 1, "below-threshold observation must fire one email"
    assert calls[0]["alert_id"] == alert.id
    assert calls[0]["price_cents"] == 8_000

    alert = _reload(alert)
    assert alert.last_fired_at is not None
    assert alert.last_fired_at == observed_at or alert.last_fired_at.replace(tzinfo=UTC) == observed_at


def test_above_threshold_skips(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A price over the threshold sends nothing and leaves the alert untouched."""
    user = _make_user(db_session, "above")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=5_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=10_000,
        observed_at=datetime.now(UTC),
    )

    assert calls == [], "above-threshold observation must not fire"
    alert = _reload(alert)
    assert alert.last_fired_at is None


def test_at_threshold_fires(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """price_cents == threshold_cents is "at or below" → fires."""
    user = _make_user(db_session, "at")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    _make_alert(db_session, user, part, threshold_cents=7_500)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=7_500,
        observed_at=datetime.now(UTC),
    )
    assert len(calls) == 1


def test_24h_cooldown_suppresses_second_fire(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second qualifying price inside the cooldown does not fire."""
    user = _make_user(db_session, "cooldown_supp")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    fired_at = datetime.now(UTC) - timedelta(hours=1)
    _make_alert(db_session, user, part, threshold_cents=10_000, last_fired_at=fired_at)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=datetime.now(UTC),
    )

    assert calls == [], "alert within 24h cooldown must not re-fire"


def test_cooldown_reset_after_25h_fires_again(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A qualifying price after the cooldown fires again."""
    user = _make_user(db_session, "cooldown_reset")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    fired_at = datetime.now(UTC) - timedelta(hours=25)
    alert = _make_alert(db_session, user, part, threshold_cents=10_000, last_fired_at=fired_at)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    new_observed = datetime.now(UTC)
    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=new_observed,
    )

    assert len(calls) == 1, "alert past 24h cooldown must re-fire"
    alert = _reload(alert)
    assert alert.last_fired_at == new_observed or (
        alert.last_fired_at is not None and alert.last_fired_at.replace(tzinfo=UTC) == new_observed
    )


def test_alert_on_one_part_does_not_fire_on_another_part(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Alice's alert on part A must not fire on bob's listing observation on part B."""
    alice = _make_user(db_session, "iso_alice")
    bob = _make_user(db_session, "iso_bob")
    part_a = _make_part(db_session, alice, name="part_a")
    part_b = _make_part(db_session, bob, name="part_b")
    retailer = _make_retailer(db_session)
    _make_alert(db_session, alice, part_a, threshold_cents=10_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part_b.id,
        retailer_id=retailer.id,
        price_cents=1_000,
        observed_at=datetime.now(UTC),
    )

    assert calls == [], "alert on part_a must not fire when part_b is observed"


def test_send_failure_leaves_last_fired_at_unchanged(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed send leaves the fire time unchanged so the next observation retries."""
    user = _make_user(db_session, "send_fail")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=10_000)
    assert alert.last_fired_at is None

    stub, calls = _stub_email_send(return_value=False)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=datetime.now(UTC),
    )

    assert len(calls) == 1, "evaluator must attempt the send"
    alert = _reload(alert)
    assert alert.last_fired_at is None, "SES failure must leave last_fired_at None so the next observation retries"


def test_exception_in_one_alert_does_not_block_another(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """When one alert's send raises, the other alert on the same part still fires."""
    alice = _make_user(db_session, "exc_alice")
    bob = _make_user(db_session, "exc_bob")
    part = _make_part(db_session, alice)
    retailer = _make_retailer(db_session)

    bad_alert = _make_alert(db_session, alice, part, threshold_cents=10_000)
    good_alert = _make_alert(db_session, bob, part, threshold_cents=9_000)

    calls: list[dict[str, Any]] = []

    def flaky_send(to_email: str, part: Any, retailer: Any, price_cents: int, alert: Any) -> bool:
        """Raise for the first alert and record the rest."""
        if alert.id == bad_alert.id:
            msg = "simulated SES blowup for the first alert"
            raise RuntimeError(msg)
        calls.append({"alert_id": alert.id})
        return True

    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", flaky_send)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_500,
        observed_at=datetime.now(UTC),
    )

    assert len(calls) == 1
    assert calls[0]["alert_id"] == good_alert.id

    bad_alert = _reload(bad_alert)
    assert bad_alert.last_fired_at is None
    good_alert = _reload(good_alert)
    assert good_alert.last_fired_at is not None


def test_inactive_alert_is_skipped(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inactive alert is never evaluated."""
    user = _make_user(db_session, "inactive")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    _make_alert(db_session, user, part, threshold_cents=10_000, active=False)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=datetime.now(UTC),
    )
    assert calls == []


def test_create_or_update_listing_and_price_does_not_invoke_evaluator(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The price write persists the price and never evaluates alerts or reaches mail."""
    user = _make_user(db_session, "chokepoint")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    _make_alert(db_session, user, part, threshold_cents=12_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    create_or_update_listing_and_price(
        part_id=part.id,
        retailer_id=retailer.id,
        product_url="https://example.com/p/1",
        price_cents=11_000,
    )

    assert calls == []
    listing = PartListingRepository().get_by_part_and_retailer(part.id, retailer.id)
    assert listing is not None
    assert listing.last_known_price_cents == 11_000

    assert listing.last_price_updated_at is not None
    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=listing.last_known_price_cents,
        observed_at=listing.last_price_updated_at,
    )
    assert len(calls) == 1


def test_observation_older_than_alert_creation_sends_nothing(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A replayed observation from before the subscription existed never fires it."""
    user = _make_user(db_session, "stale_create")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    observed_at = datetime.now(UTC) - timedelta(minutes=30)
    alert = create_or_update_alert(user.id, part.id, threshold_cents=10_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(part_id=part.id, retailer_id=retailer.id, price_cents=8_000, observed_at=observed_at)

    assert calls == [], "an observation older than the alert must not fire it"
    assert _reload(alert).last_fired_at is None


def test_observation_older_than_reactivation_sends_nothing(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-subscribing to a soft-deleted alert re-arms it from now, not from its creation."""
    user = _make_user(db_session, "stale_reactivate")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=10_000, armed_at=datetime.now(UTC) - timedelta(days=3))
    assert deactivate_alert(alert.id, user.id)
    observed_at = datetime.now(UTC) - timedelta(minutes=30)
    create_or_update_alert(user.id, part.id, threshold_cents=10_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(part_id=part.id, retailer_id=retailer.id, price_cents=8_000, observed_at=observed_at)

    assert calls == [], "an observation older than the re-activation must not fire"


def test_observation_older_than_threshold_change_sends_nothing(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raising the threshold does not let an earlier observation fire under the new one."""
    user = _make_user(db_session, "stale_threshold")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=5_000, armed_at=datetime.now(UTC) - timedelta(days=3))
    observed_at = datetime.now(UTC) - timedelta(minutes=30)
    update_alert(alert, threshold_cents=10_000)

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(part_id=part.id, retailer_id=retailer.id, price_cents=8_000, observed_at=observed_at)

    assert calls == [], "an observation older than the threshold change must not fire"


def test_observation_after_arming_fires(db_session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An observation newer than the alert's arming fires as before."""
    user = _make_user(db_session, "fresh_after_arm")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    _make_alert(db_session, user, part, threshold_cents=10_000, armed_at=datetime.now(UTC) - timedelta(hours=1))

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=datetime.now(UTC) - timedelta(minutes=30),
    )

    assert len(calls) == 1


def test_legacy_alert_without_armed_at_falls_back_to_updated_at(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items written before armed_at existed compare against updated_at instead."""
    user = _make_user(db_session, "stale_legacy")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    alert = _make_alert(db_session, user, part, threshold_cents=10_000)
    assert alert.armed_at is None

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=alert.updated_at - timedelta(minutes=1),
    )
    assert calls == [], "an observation older than a legacy alert's updated_at must not fire"

    evaluate_alerts_for_listing(
        part_id=part.id,
        retailer_id=retailer.id,
        price_cents=8_000,
        observed_at=datetime.now(UTC),
    )
    assert len(calls) == 1


@pytest.mark.parametrize(("hours_since_fire", "expected_sends"), [(1, 0), (23, 0), (25, 1)])
def test_cooldown_is_unchanged_for_an_armed_alert(
    db_session: Any, monkeypatch: pytest.MonkeyPatch, hours_since_fire: int, expected_sends: int
) -> None:
    """The 24 hour cooldown still governs observations newer than the alert's arming."""
    user = _make_user(db_session, f"cooldown_armed_{hours_since_fire}")
    part = _make_part(db_session, user)
    retailer = _make_retailer(db_session)
    observed_at = datetime.now(UTC)
    _make_alert(
        db_session,
        user,
        part,
        threshold_cents=10_000,
        armed_at=observed_at - timedelta(days=3),
        last_fired_at=observed_at - timedelta(hours=hours_since_fire),
    )

    stub, calls = _stub_email_send(return_value=True)
    monkeypatch.setattr("app.domains.admin.services.price_drop_alert_email.send_price_drop_alert_email", stub)

    evaluate_alerts_for_listing(part_id=part.id, retailer_id=retailer.id, price_cents=8_000, observed_at=observed_at)

    assert len(calls) == expected_sends
