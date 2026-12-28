"""Endpoint tests for the per user price alert routes.

Covers subscribe, list, patch, soft delete and the authentication and validation refusals.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from webbpulse.email_unsubscribe import mint_unsubscribe_token, read_unsubscribe_token
from webbpulse.security import create_token

from app.common.api.dependencies.auth import ALGORITHM, create_access_token
from app.common.core.config import settings
from app.common.db.dynamo.catalog import Part as DBPart
from app.common.db.dynamo.part_price_alerts import PartPriceAlertRepository
from app.common.db.dynamo.users import User as DBUser
from app.common.db.dynamo.users import UserRepository
from app.domains.admin.services.price_drop_alert_email import unsubscribe_url
from tests.conftest import INVALID_UUID_STR, get_default_category_id, save_catalog
from tests.domains.users.test_users import create_and_login_user, get_auth_headers

ALERTS_PATH = f"{settings.API_STR}/part-price-alerts"


def _make_part(db: Any, owner: DBUser, *, name: str = "Brake Disc") -> DBPart:
    """Build a minimal part owned by the given user, with no listings or history."""
    part = DBPart(
        name=f"{name}_{uuid.uuid4().hex[:8]}",
        category_id=get_default_category_id(db),
        user_id=owner.id,
        is_universal=True,
    )
    return save_catalog(part)


def _create_user_part_pair(client: TestClient, db_session: Any, suffix: str) -> tuple[dict[str, Any], str, DBPart]:
    """Convenience: register+login a user, return (user_dict, token, owned_part)."""
    user_info, token = create_and_login_user(client, suffix)
    db_user = UserRepository().get_by_username(user_info["username"])
    assert db_user is not None
    part = _make_part(db_session, db_user, name=f"part_{suffix}")
    return user_info, token, part


def test_subscribe_requires_auth(client: TestClient, db_session: Any) -> None:
    """POST without a Bearer token must 401."""
    user_info, _ = create_and_login_user(client, "alerts_anon_seed")
    db_user = UserRepository().get_by_username(user_info["username"])
    assert db_user is not None
    part = _make_part(db_session, db_user)

    response = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
    )
    assert response.status_code == 401


def test_list_me_requires_auth(client: TestClient) -> None:
    """Listing my alerts requires an authenticated caller."""
    response = client.get(f"{ALERTS_PATH}/me")
    assert response.status_code == 401


def test_patch_requires_auth(client: TestClient) -> None:
    """Patching an alert requires an authenticated caller."""
    response = client.patch(
        f"{ALERTS_PATH}/{INVALID_UUID_STR}",
        json={"threshold_cents": 1000},
    )
    assert response.status_code == 401


def test_delete_requires_auth(client: TestClient) -> None:
    """Deleting an alert requires an authenticated caller."""
    response = client.delete(f"{ALERTS_PATH}/{INVALID_UUID_STR}")
    assert response.status_code == 401


def test_subscribe_creates_new_alert(client: TestClient, db_session: Any) -> None:
    """Subscribing creates an active alert at the requested threshold."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_create_new")
    headers = get_auth_headers(token)

    response = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 9999},
        headers=headers,
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["part_id"] == str(part.id)
    assert body["threshold_cents"] == 9999
    assert body["active"] is True
    assert body["last_fired_at"] is None
    assert "id" in body
    assert "created_at" in body
    assert "updated_at" in body


def test_subscribe_unknown_part_returns_404(client: TestClient, db_session: Any) -> None:
    """Subscribing to an unknown part answers not found."""
    _, token = create_and_login_user(client, "alerts_unknown_part")
    headers = get_auth_headers(token)

    response = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": INVALID_UUID_STR, "threshold_cents": 1000},
        headers=headers,
    )
    assert response.status_code == 404, response.text
    body = response.json()
    assert body.get("error_code") == "NOT_FOUND"


def test_subscribe_negative_threshold_returns_422(client: TestClient, db_session: Any) -> None:
    """A negative threshold is a validation error."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_neg_threshold")
    headers = get_auth_headers(token)

    response = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": -1},
        headers=headers,
    )
    assert response.status_code == 422, response.text


def test_resubscribe_updates_threshold_idempotent(client: TestClient, db_session: Any) -> None:
    """Re-POSTing with the same (user, part) updates threshold instead of inserting."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_resubscribe")
    headers = get_auth_headers(token)

    first = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 5000},
        headers=headers,
    )
    assert first.status_code == 201
    first_id = first.json()["id"]

    second = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 7500},
        headers=headers,
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["id"] == first_id, "Re-subscribe must reuse the existing row, not insert a new one"
    assert body["threshold_cents"] == 7500
    assert body["active"] is True

    rows = PartPriceAlertRepository().list_by_part(part.id)
    assert len(rows) == 1


def test_resubscribe_reactivates_soft_deleted_alert(client: TestClient, db_session: Any) -> None:
    """Resubscribing reactivates a soft deleted alert and updates its threshold.

    The same row is reused rather than a duplicate created.
    """
    _, token, part = _create_user_part_pair(client, db_session, "alerts_reactivate")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    assert create_resp.status_code == 201
    alert_id = create_resp.json()["id"]

    delete_resp = client.delete(f"{ALERTS_PATH}/{alert_id}", headers=headers)
    assert delete_resp.status_code == 204

    re_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 4200},
        headers=headers,
    )
    assert re_resp.status_code == 201, re_resp.text
    body = re_resp.json()
    assert body["id"] == alert_id
    assert body["active"] is True
    assert body["threshold_cents"] == 4200


def test_list_me_returns_only_current_users_alerts(client: TestClient, db_session: Any) -> None:
    """Cross-user isolation: alice's /me must NOT include bob's alerts."""
    _alice_info, alice_token, alice_part = _create_user_part_pair(client, db_session, "alerts_isolation_alice")
    _bob_info, bob_token, bob_part = _create_user_part_pair(client, db_session, "alerts_isolation_bob")
    alice_headers = get_auth_headers(alice_token)
    bob_headers = get_auth_headers(bob_token)

    r_a = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(alice_part.id), "threshold_cents": 1000},
        headers=alice_headers,
    )
    assert r_a.status_code == 201
    alice_alert_id = r_a.json()["id"]

    r_b = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(bob_part.id), "threshold_cents": 2000},
        headers=bob_headers,
    )
    assert r_b.status_code == 201
    bob_alert_id = r_b.json()["id"]

    alice_list = client.get(f"{ALERTS_PATH}/me", headers=alice_headers)
    assert alice_list.status_code == 200, alice_list.text
    alice_ids = {a["id"] for a in alice_list.json()}
    assert alice_alert_id in alice_ids
    assert bob_alert_id not in alice_ids

    bob_list = client.get(f"{ALERTS_PATH}/me", headers=bob_headers)
    assert bob_list.status_code == 200
    bob_ids = {a["id"] for a in bob_list.json()}
    assert bob_alert_id in bob_ids
    assert alice_alert_id not in bob_ids


def test_list_me_excludes_inactive_alerts(client: TestClient, db_session: Any) -> None:
    """Listing my alerts omits inactive ones."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_list_excludes_inactive")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]
    client.delete(f"{ALERTS_PATH}/{alert_id}", headers=headers)

    list_resp = client.get(f"{ALERTS_PATH}/me", headers=headers)
    assert list_resp.status_code == 200
    ids = {a["id"] for a in list_resp.json()}
    assert alert_id not in ids


def test_patch_threshold_updates_value(client: TestClient, db_session: Any) -> None:
    """Patching the threshold stores the new value."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_patch_threshold")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 3000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    patch_resp = client.patch(
        f"{ALERTS_PATH}/{alert_id}",
        json={"threshold_cents": 5500},
        headers=headers,
    )
    assert patch_resp.status_code == 200, patch_resp.text
    body = patch_resp.json()
    assert body["threshold_cents"] == 5500
    assert body["id"] == alert_id


def test_patch_negative_threshold_returns_422(client: TestClient, db_session: Any) -> None:
    """Patching to a negative threshold is a validation error."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_patch_neg")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 3000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    patch_resp = client.patch(
        f"{ALERTS_PATH}/{alert_id}",
        json={"threshold_cents": -50},
        headers=headers,
    )
    assert patch_resp.status_code == 422, patch_resp.text


def test_patch_by_non_owner_returns_404(client: TestClient, db_session: Any) -> None:
    """Patching another user's alert must look identical to 'not found'."""
    _, alice_token, part = _create_user_part_pair(client, db_session, "alerts_patch_owner_alice")
    _, bob_token = create_and_login_user(client, "alerts_patch_owner_bob")

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=get_auth_headers(alice_token),
    )
    alert_id = create_resp.json()["id"]

    patch_resp = client.patch(
        f"{ALERTS_PATH}/{alert_id}",
        json={"threshold_cents": 2000},
        headers=get_auth_headers(bob_token),
    )
    assert patch_resp.status_code == 404, patch_resp.text


def test_delete_sets_active_false(client: TestClient, db_session: Any) -> None:
    """Deleting an alert deactivates it rather than removing the row."""
    _, token, part = _create_user_part_pair(client, db_session, "alerts_delete_soft")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    delete_resp = client.delete(f"{ALERTS_PATH}/{alert_id}", headers=headers)
    assert delete_resp.status_code == 204, delete_resp.text

    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None, "soft-delete should keep the row in the DB"
    assert row.active is False


def test_delete_by_non_owner_returns_404(client: TestClient, db_session: Any) -> None:
    """Bob trying to DELETE alice's alert must 404 (not 403, not 204)."""
    _, alice_token, part = _create_user_part_pair(client, db_session, "alerts_del_owner_alice")
    _, bob_token = create_and_login_user(client, "alerts_del_owner_bob")

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=get_auth_headers(alice_token),
    )
    alert_id = create_resp.json()["id"]

    delete_resp = client.delete(f"{ALERTS_PATH}/{alert_id}", headers=get_auth_headers(bob_token))
    assert delete_resp.status_code == 404, delete_resp.text

    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    assert row.active is True


def test_delete_unknown_alert_returns_404(client: TestClient, db_session: Any) -> None:
    """Deleting an unknown alert answers not found."""
    _, token = create_and_login_user(client, "alerts_del_unknown")
    headers = get_auth_headers(token)
    response = client.delete(f"{ALERTS_PATH}/{INVALID_UUID_STR}", headers=headers)
    assert response.status_code == 404


def _build_unsubscribe_token(alert_id: str, *, purpose: str = "price_alert_unsubscribe") -> str:
    """Mint the legacy (CAR-56) token links mailed before PLAT-208 carry.

    Parameterized on the purpose so bad-purpose rejection is testable without
    mocking the email sender. The route honours these until their expiry.
    """
    return create_access_token(
        data={"sub": str(alert_id), "purpose": purpose},
        expires_delta=timedelta(days=30),
    )


def _confirm(client: TestClient, token: str) -> Response:
    """Post a token to the confirm endpoint the way the confirm page's button does."""
    return client.post(f"{ALERTS_PATH}/unsubscribe/confirm", json={"token": token})


def test_unsubscribe_get_redirects_to_the_confirm_page_and_changes_nothing(client: TestClient, db_session: Any) -> None:
    """A link scanner opening a valid link leaves the alert on; the redirect carries the token."""
    alert_id = _create_alert(client, db_session, "unsub_get_safe")
    token = _token_for_alert_minted_for(alert_id, _owner_of(alert_id))

    response = client.get(f"{ALERTS_PATH}/unsubscribe", params={"token": token}, follow_redirects=False)

    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}" == settings.frontend_base_url
    assert location.path == "/alerts/unsubscribe"
    assert location.query == ""
    assert parse_qs(location.fragment) == {"token": [token]}
    assert _is_active(alert_id) is True


def test_unsubscribe_get_leaves_a_legacy_links_alert_active(client: TestClient, db_session: Any) -> None:
    """A legacy link's GET changes nothing either."""
    alert_id = _create_alert(client, db_session, "unsub_get_safe_legacy")

    response = client.get(
        f"{ALERTS_PATH}/unsubscribe",
        params={"token": _build_unsubscribe_token(alert_id)},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert _is_active(alert_id) is True


def test_unsubscribe_get_escapes_the_token_it_carries(client: TestClient) -> None:
    """A token cannot add its own parts to the redirect URL."""
    token = "x&next=https://evil.example#y"

    response = client.get(f"{ALERTS_PATH}/unsubscribe", params={"token": token}, follow_redirects=False)

    location = urlparse(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}" == settings.frontend_base_url
    assert parse_qs(location.fragment) == {"token": [token]}


def test_confirm_deactivates_a_legacy_links_alert(client: TestClient, db_session: Any) -> None:
    """A link mailed before the shared token still unsubscribes from the confirm page."""
    alert_id = _create_alert(client, db_session, "unsub_confirm_legacy")

    response = _confirm(client, _build_unsubscribe_token(alert_id))

    assert response.status_code == 204
    assert _is_active(alert_id) is False


def test_confirm_does_not_read_a_token_from_the_query(client: TestClient, db_session: Any) -> None:
    """The confirm endpoint takes its token from the body only."""
    alert_id = _create_alert(client, db_session, "unsub_confirm_query")

    response = client.post(f"{ALERTS_PATH}/unsubscribe/confirm", params={"token": _build_unsubscribe_token(alert_id)})

    assert response.status_code == 422
    assert _is_active(alert_id) is True


def test_preview_names_the_watched_part_and_changes_nothing(client: TestClient, db_session: Any) -> None:
    """The preview answers the part's name and nothing else, leaving the alert on."""
    alert_id = _create_alert(client, db_session, "unsub_preview")
    token = _token_for_alert_minted_for(alert_id, _owner_of(alert_id))

    response = client.post(f"{ALERTS_PATH}/unsubscribe/preview", json={"token": token})

    assert response.status_code == 200
    body = response.json()
    assert list(body) == ["part_name"]
    assert body["part_name"].startswith("part_unsub_preview_")
    assert _is_active(alert_id) is True


def test_preview_reads_a_legacy_link(client: TestClient, db_session: Any) -> None:
    """The preview honours a link mailed before the shared token."""
    alert_id = _create_alert(client, db_session, "unsub_preview_legacy")

    response = client.post(f"{ALERTS_PATH}/unsubscribe/preview", json={"token": _build_unsubscribe_token(alert_id)})

    assert response.status_code == 200
    assert response.json()["part_name"].startswith("part_unsub_preview_legacy_")


def test_preview_refuses_a_token_minted_for_another_user(client: TestClient, db_session: Any) -> None:
    """A mismatched owner gets the same answer as a garbage token, so nothing about the alert leaks."""
    alert_id = _create_alert(client, db_session, "unsub_preview_owner")
    path = f"{ALERTS_PATH}/unsubscribe/preview"

    mismatched = client.post(path, json={"token": _token_for_alert_minted_for(alert_id, str(uuid.uuid4()))})
    garbage = client.post(path, json={"token": "not-a-jwt"})

    assert mismatched.status_code == garbage.status_code == 400
    assert "part_name" not in mismatched.json()


@pytest.mark.parametrize("endpoint", ["confirm", "preview"])
def test_a_refused_token_is_never_logged(client: TestClient, caplog: pytest.LogCaptureFixture, endpoint: str) -> None:
    """A refusal logs why, not the token."""
    token = "not-a-jwt-but-secret"

    with caplog.at_level(logging.DEBUG):
        response = client.post(f"{ALERTS_PATH}/unsubscribe/{endpoint}", json={"token": token})

    assert response.status_code == 400
    assert "price_alert_unsubscribe_token_refused" in caplog.text
    assert token not in caplog.text


def test_confirm_refuses_a_token_with_the_wrong_purpose(client: TestClient, db_session: Any) -> None:
    """Token with purpose != 'price_alert_unsubscribe' must not unsubscribe."""
    _, token, part = _create_user_part_pair(client, db_session, "unsub_bad_purpose")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    bogus_token = _build_unsubscribe_token(alert_id, purpose="verify_email")
    response = _confirm(client, bogus_token)
    assert response.status_code == 400

    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    assert row.active is True


def _token_with_audience(alert_id: str, audience: str | None) -> str:
    """Sign an unsubscribe-shaped token with the real key but the given audience.

    Args:
        alert_id: The alert the token names in `sub`.
        audience: The `aud` claim to set, or `None` to leave it out.

    Returns:
        The signed JWT.
    """
    return create_token(
        {"sub": str(alert_id), "purpose": "price_alert_unsubscribe"},
        settings.SECRET_KEY,
        expires_in=timedelta(days=30),
        algorithm=ALGORITHM,
        audience=audience,
    )


@pytest.mark.parametrize(
    ("suffix", "audience"),
    [("unsub_no_aud", None), ("unsub_other_aud", "carmodpicker:verify-email")],
)
def test_confirm_refuses_a_token_without_the_unsubscribe_audience(
    client: TestClient, db_session: Any, suffix: str, audience: str | None
) -> None:
    """A same-key token with no audience, or another one, must not unsubscribe."""
    _, token, part = _create_user_part_pair(client, db_session, suffix)
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    response = _confirm(client, _token_with_audience(alert_id, audience))
    assert response.status_code == 400

    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    assert row.active is True


def _create_alert(client: TestClient, db_session: Any, suffix: str) -> str:
    """Create one alert for a fresh user and return its id."""
    _, token, part = _create_user_part_pair(client, db_session, suffix)
    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=get_auth_headers(token),
    )
    assert create_resp.status_code == 201
    alert_id: str = create_resp.json()["id"]
    return alert_id


def _is_active(alert_id: str) -> bool:
    """Whether the alert row is still active."""
    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    return row.active


def test_the_emailed_unsubscribe_url_unsubscribes_once_confirmed(client: TestClient, db_session: Any) -> None:
    """The link the alert email embeds is a shared unsubscribe token that works after confirming."""
    alert_id = _create_alert(client, db_session, "unsub_email_url")
    alert = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert alert is not None

    url = urlparse(unsubscribe_url(alert))
    unsubscribe_token = parse_qs(url.query)["token"][0]
    grant = read_unsubscribe_token(unsubscribe_token, secret=settings.SECRET_KEY)
    assert grant.subject == str(alert.user_id)
    assert grant.list_id == f"price-alert:{alert_id}"

    response = client.get(url.path, params={"token": unsubscribe_token}, follow_redirects=False)
    assert response.status_code == 302
    assert _is_active(alert_id) is True

    carried = parse_qs(urlparse(response.headers["location"]).fragment)["token"][0]
    assert _confirm(client, carried).status_code == 204
    assert _is_active(alert_id) is False


def test_one_click_post_unsubscribes_with_the_emailed_token(client: TestClient, db_session: Any) -> None:
    """A mail client's RFC 8058 POST to the header URL deactivates the alert and answers 204."""
    alert_id = _create_alert(client, db_session, "unsub_one_click")
    alert = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert alert is not None
    url = urlparse(unsubscribe_url(alert))

    response = client.post(
        url.path,
        params=parse_qs(url.query),
        content="List-Unsubscribe=One-Click",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 204
    assert _is_active(alert_id) is False


def test_one_click_post_honours_a_legacy_link(client: TestClient, db_session: Any) -> None:
    """A link mailed before PLAT-208 still unsubscribes by one-click during its 30 days."""
    alert_id = _create_alert(client, db_session, "unsub_one_click_legacy")

    response = client.post(f"{ALERTS_PATH}/unsubscribe", params={"token": _build_unsubscribe_token(alert_id)})

    assert response.status_code == 204
    assert _is_active(alert_id) is False


def _token_for_alert_minted_for(alert_id: str, subject: str) -> str:
    """Mint a validly signed shared unsubscribe token for one alert with the given subject."""
    return mint_unsubscribe_token(subject, f"price-alert:{alert_id}", secret=settings.SECRET_KEY, ttl=timedelta(days=1))


def _owner_of(alert_id: str) -> str:
    """The user id of the alert's owner."""
    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    return str(row.user_id)


def test_confirm_refuses_a_token_minted_for_another_user(client: TestClient, db_session: Any) -> None:
    """A signed token whose subject does not own the alert is refused and keeps the alert."""
    victim_alert = _create_alert(client, db_session, "unsub_owner_victim")
    other_alert = _create_alert(client, db_session, "unsub_owner_other")
    token = _token_for_alert_minted_for(victim_alert, _owner_of(other_alert))

    response = _confirm(client, token)

    assert response.status_code == 400
    assert _is_active(victim_alert) is True


def test_one_click_post_refuses_a_token_minted_for_another_user(client: TestClient, db_session: Any) -> None:
    """A one-click POST whose token subject does not own the alert answers 400 and keeps the alert."""
    victim_alert = _create_alert(client, db_session, "unsub_owner_victim_post")
    other_alert = _create_alert(client, db_session, "unsub_owner_other_post")
    token = _token_for_alert_minted_for(victim_alert, _owner_of(other_alert))

    response = client.post(f"{ALERTS_PATH}/unsubscribe", params={"token": token})

    assert response.status_code == 400
    assert _is_active(victim_alert) is True


def test_a_mismatched_owner_answers_like_a_missing_alert(client: TestClient, db_session: Any) -> None:
    """Refusing another user's alert is indistinguishable from naming no alert at all."""
    victim_alert = _create_alert(client, db_session, "unsub_owner_oracle")
    subject = str(uuid.uuid4())

    owned_elsewhere = client.post(
        f"{ALERTS_PATH}/unsubscribe", params={"token": _token_for_alert_minted_for(victim_alert, subject)}
    )
    missing = client.post(
        f"{ALERTS_PATH}/unsubscribe", params={"token": _token_for_alert_minted_for(str(uuid.uuid4()), subject)}
    )

    assert (owned_elsewhere.status_code, owned_elsewhere.content) == (missing.status_code, missing.content)
    assert _is_active(victim_alert) is True


def test_confirm_accepts_a_token_minted_for_the_owner(client: TestClient, db_session: Any) -> None:
    """A signed token whose subject owns the alert answers 204 and unsubscribes it."""
    alert_id = _create_alert(client, db_session, "unsub_owner_match_get")
    token = _token_for_alert_minted_for(alert_id, _owner_of(alert_id))

    response = _confirm(client, token)

    assert response.status_code == 204
    assert _is_active(alert_id) is False


def test_one_click_post_accepts_a_token_minted_for_the_owner(client: TestClient, db_session: Any) -> None:
    """A one-click POST whose token subject owns the alert answers 204 and unsubscribes it."""
    alert_id = _create_alert(client, db_session, "unsub_owner_match_post")
    token = _token_for_alert_minted_for(alert_id, _owner_of(alert_id))

    response = client.post(f"{ALERTS_PATH}/unsubscribe", params={"token": token})

    assert response.status_code == 204
    assert _is_active(alert_id) is False


def test_one_click_post_refuses_a_bad_token(client: TestClient, db_session: Any) -> None:
    """An invalid token answers 400 and touches nothing."""
    response = client.post(f"{ALERTS_PATH}/unsubscribe", params={"token": "not-a-jwt"})

    assert response.status_code == 400


def test_confirm_refuses_a_shared_token_for_another_list(client: TestClient, db_session: Any) -> None:
    """A valid shared unsubscribe token for a list that is not a price alert does not unsubscribe."""
    alert_id = _create_alert(client, db_session, "unsub_other_list")
    other_list = mint_unsubscribe_token(
        "someone", f"newsletter:{alert_id}", secret=settings.SECRET_KEY, ttl=timedelta(days=1)
    )

    response = _confirm(client, other_list)

    assert response.status_code == 400
    assert _is_active(alert_id) is True


def test_confirm_refuses_an_expired_shared_token(client: TestClient, db_session: Any) -> None:
    """An expired shared token is refused rather than retried as a legacy one."""
    alert_id = _create_alert(client, db_session, "unsub_shared_expired")
    expired = mint_unsubscribe_token(
        "someone",
        f"price-alert:{alert_id}",
        secret=settings.SECRET_KEY,
        ttl=timedelta(days=1),
        now=datetime.now(UTC) - timedelta(days=2),
    )

    response = _confirm(client, expired)

    assert response.status_code == 400
    assert _is_active(alert_id) is True


def test_confirm_refuses_an_expired_legacy_token(client: TestClient, db_session: Any) -> None:
    """An expired token answers 400 and leaves the alert untouched."""
    _, token, part = _create_user_part_pair(client, db_session, "unsub_expired")
    headers = get_auth_headers(token)

    create_resp = client.post(
        f"{ALERTS_PATH}/",
        json={"part_id": str(part.id), "threshold_cents": 1000},
        headers=headers,
    )
    alert_id = create_resp.json()["id"]

    expired_token = create_access_token(
        data={"sub": str(alert_id), "purpose": "price_alert_unsubscribe"},
        expires_delta=timedelta(seconds=-10),
    )
    response = _confirm(client, expired_token)
    assert response.status_code == 400

    row = PartPriceAlertRepository().get(uuid.UUID(alert_id))
    assert row is not None
    assert row.active is True


def test_confirm_refuses_a_garbage_token(client: TestClient, db_session: Any) -> None:
    """Random non-JWT garbage answers 400, not 500."""
    response = _confirm(client, "not-a-jwt")
    assert response.status_code == 400


def test_confirm_refuses_a_non_uuid_sub(client: TestClient, db_session: Any) -> None:
    """JWT with a `sub` that isn't a UUID answers 400, not 500."""
    bad_token = create_access_token(
        data={"sub": "not-a-uuid", "purpose": "price_alert_unsubscribe"},
        expires_delta=timedelta(days=1),
    )
    response = _confirm(client, bad_token)
    assert response.status_code == 400


def test_confirm_refuses_an_unknown_alert_id(client: TestClient, db_session: Any) -> None:
    """Well-formed token referencing a nonexistent alert answers 400."""
    fake_token = _build_unsubscribe_token(INVALID_UUID_STR)
    response = _confirm(client, fake_token)
    assert response.status_code == 400


def test_unsubscribe_is_registered_before_parameterised_routes() -> None:
    """The unsubscribe literal is registered ahead of every parameterised sibling route."""
    from app.domains.admin.endpoints.part_price_alerts import router

    paths = [path for route in router.routes if (path := getattr(route, "path", None))]

    assert "/unsubscribe" in paths, paths
    unsubscribe_index = paths.index("/unsubscribe")

    parameterised_indexes = [index for index, path in enumerate(paths) if "{alert_id}" in path]
    assert parameterised_indexes, paths

    assert unsubscribe_index < min(parameterised_indexes), (
        f"/unsubscribe must be registered before the /{{alert_id}} routes, got order {paths}"
    )
