"""Covers the CarModPicker identity hooks and the conditional mount of the identity package router.

This product's own auth policy, the issuer guard, the public paths, and the legacy handlers winning
the two colliding routes.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from webbpulse.testing import FakeKms

from app.common.db.dynamo.users import User, UserRepository
from app.domains.identity.identity_hooks import CarModPickerIdentityHooks
from tests.entrypoints.test_route_split import _effective_routes, _pairs

ISSUER = "https://api.staging.carmodpicker.com/api/auth"
AUDIENCE = "carmodpicker-staging-api"
KEY_ARN = "arn:aws:kms:us-west-2:748861776298:key/11111111-2222-3333-4444-555555555555"
DATA_KEY_ARN = "arn:aws:kms:us-west-2:748861776298:key/99999999-8888-7777-6666-555555555555"

PACKAGE_PATHS = (
    ("GET", "/api/auth/.well-known/openid-configuration"),
    ("GET", "/api/auth/.well-known/jwks.json"),
    ("GET", "/api/auth/health"),
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/password"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/logout-all"),
    ("POST", "/api/auth/verify-email"),
    ("POST", "/api/auth/verify-email/confirm"),
    ("POST", "/api/auth/reset"),
    ("POST", "/api/auth/reset/confirm"),
    ("POST", "/api/auth/login/totp"),
    ("POST", "/api/auth/totp/enrol"),
    ("POST", "/api/auth/totp/activate"),
    ("POST", "/api/auth/totp/disable"),
    ("POST", "/api/auth/recovery-codes"),
    ("POST", "/api/auth/step-up"),
    ("GET", "/api/auth/oauth/providers"),
    ("GET", "/api/auth/passkeys/availability"),
    ("POST", "/api/auth/email/change"),
    ("POST", "/api/auth/email/change/confirm"),
    ("GET", "/api/auth/sessions"),
    ("POST", "/api/auth/sessions/revoke-others"),
    ("DELETE", "/api/auth/sessions/{family_id}"),
)

PASS_THROUGH_PATHS = (("POST", "/events"),)

COLLISIONS = (
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/verify-email"),
)


@pytest.fixture(scope="module")
def private_key() -> rsa.RSAPrivateKey:
    """One 2048-bit key for the module. Generation is slow enough to share."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def identity_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The IDENTITY_ environment the deployed identity function receives, with the signing key arns as JSON.

    That is what Terraform renders.
    """
    from app.common.core.config import settings as app_settings

    monkeypatch.setenv("IDENTITY_ENVIRONMENT", "staging")
    monkeypatch.setenv("IDENTITY_ISSUER", ISSUER)
    monkeypatch.setenv("IDENTITY_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("IDENTITY_SIGNING_KEY_ARNS", json.dumps([KEY_ARN]))
    monkeypatch.setenv("IDENTITY_DATA_KEY_ARN", DATA_KEY_ARN)
    monkeypatch.setenv("IDENTITY_COOKIE_DOMAIN", "staging.carmodpicker.com")
    monkeypatch.setenv("IDENTITY_RP_ID", "staging.carmodpicker.com")
    monkeypatch.setenv("IDENTITY_RP_NAME", "CarModPicker")
    monkeypatch.setenv("IDENTITY_PRODUCT_NAME", "CarModPicker")
    monkeypatch.setenv("IDENTITY_SUPPORT_EMAIL", "support@carmodpicker.com")
    monkeypatch.setenv("IDENTITY_FRONTEND_BASE_URL", "https://staging.carmodpicker.com")
    monkeypatch.setenv("IDENTITY_EMAIL_FROM", "no-reply@staging.carmodpicker.com")
    monkeypatch.setenv("IDENTITY_EMAIL_REQUEST_MIN_SECONDS", "0")

    monkeypatch.setenv("IDENTITY_PASSKEYS_ENABLED", "false")
    monkeypatch.setenv("IDENTITY_PASSKEYS_PASSWORDLESS", "false")

    monkeypatch.setattr(app_settings, "IDENTITY_ISSUER", ISSUER)


class FakeSes:
    """An SES v2 client that records recipients, and refuses every send while `failing`."""

    def __init__(self) -> None:
        """Start with a working client that has sent nothing."""
        self.failing = False
        self.recipients: list[str] = []

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        """Record the recipient, then answer as SES would.

        Args:
            kwargs: The SES v2 `SendEmail` parameters.

        Returns:
            The response, carrying a message id.

        Raises:
            RuntimeError: While `failing` is set.
        """
        self.recipients.extend(kwargs["Destination"]["ToAddresses"])
        if self.failing:
            msg = "SES refused the send"
            raise RuntimeError(msg)
        return {"MessageId": "fake-message-id"}


@pytest.fixture
def fake_ses() -> FakeSes:
    """The SES client the identity application sends through."""
    return FakeSes()


@pytest.fixture
def identity_app(
    identity_env: None, private_key: rsa.RSAPrivateKey, fake_ses: FakeSes, monkeypatch: pytest.MonkeyPatch
) -> Any:
    """The identity domain application built in process with the mount on, hermetic:

    boto3.client is replaced so no real client is built and no network is reached.
    """
    import boto3

    def fake_client(service: str, *args: Any, **kwargs: Any) -> Any:
        """Return the local KMS signer, refusing every service the build should not reach."""
        if service == "kms":
            return FakeKms(private_key)
        if service == "sesv2":
            return fake_ses
        msg = f"the identity router asked for an unexpected client: {service}"
        raise AssertionError(msg)

    monkeypatch.setattr(boto3, "client", fake_client)

    from app.domains.identity.entrypoint import build_app

    return build_app()


@pytest.fixture
def hooks(dynamo_tables: Any) -> CarModPickerIdentityHooks:
    """Hooks over the real repositories against moto.

    The hooks are almost entirely calls into them.
    """
    return CarModPickerIdentityHooks()


def _users(hooks: CarModPickerIdentityHooks) -> UserRepository:
    """The hooks' users repository, narrowed from the protocol's `object`."""
    repository = hooks.user_repository()
    assert isinstance(repository, UserRepository)
    return repository


def _user(**overrides: Any) -> User:
    """A user with the flags this product's policy reads, all permissive."""
    base: dict[str, Any] = {
        "username": f"user{uuid4().hex[:8]}",
        "email": f"{uuid4().hex[:8]}@example.com",
        "email_verified": True,
        "disabled": False,
        "is_superuser": False,
        "is_admin": False,
        "is_service_account": False,
    }
    base.update(overrides)
    return User(**base)


def _put_raw_attribute(user_id: str, name: str, value: Any) -> None:
    """Write an attribute the model no longer declares, straight onto the row.

    Row 13 removed `hashed_password` and `totp_secret` from
    `app/db/dynamo/users.User`, so there is no longer a way to set either
    through the model. Rows written before row 7's migration can still carry
    them until `backend/scripts/clear_legacy_credentials.py` runs, and
    `extra="ignore"` on `DynamoModel` is what lets such a row load at all. This
    reproduces that state so the tests that care can assert on it.
    """
    from app.common.db.dynamo.users import UserRepository

    repo = UserRepository()
    repo.table.update_item(
        Key={"id": user_id},
        UpdateExpression="SET #n = :v",
        ExpressionAttributeNames={"#n": name},
        ExpressionAttributeValues={":v": value},
    )


def test_the_hooks_satisfy_the_protocol_structurally() -> None:
    """The hooks satisfy the runtime checkable protocol by shape.

    So a package release that grows a hook fails here rather than at the first call in staging.
    """
    from webbpulse.identity import IdentityHooks

    assert isinstance(CarModPickerIdentityHooks(), IdentityHooks)


def test_the_hooks_inherit_nothing_from_the_package() -> None:
    """The hooks extend no package base class.

    Inheriting one would silently change a missing hook from a protocol failure into a call time error.
    """
    from webbpulse.identity import BaseIdentityHooks

    assert not issubclass(CarModPickerIdentityHooks, BaseIdentityHooks)


def test_may_authenticate_admits_an_ordinary_verified_user(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """Not raising is the only way to permit, so this asserts a silent return."""
    assert hooks.may_authenticate({"email_verified": True}) is None


@pytest.mark.parametrize(
    ("user", "error_code"),
    [
        ({"email_verified": True, "disabled": True}, "ACCOUNT_DISABLED"),
        ({"email_verified": True, "is_service_account": True}, "SERVICE_ACCOUNT"),
        ({"email_verified": False}, "EMAIL_NOT_VERIFIED"),
    ],
    ids=["disabled", "service-account", "unverified"],
)
def test_may_authenticate_refuses_each_of_this_products_three_flags(
    hooks: CarModPickerIdentityHooks, user: dict[str, Any], error_code: str
) -> None:
    """Disabled, service account and unverified each refuse with their own error code.

    The message stays uniform so it leaks nothing about the account.
    """
    from webbpulse.identity import AuthenticationRefused

    with pytest.raises(AuthenticationRefused) as caught:
        hooks.may_authenticate(user)

    assert caught.value.error_code == error_code


def test_every_refusal_carries_the_same_message(hooks: CarModPickerIdentityHooks) -> None:
    """One message for all three, so a probe cannot tell them apart."""
    from webbpulse.identity import AuthenticationRefused

    messages = set()
    for user in (
        {"email_verified": True, "disabled": True},
        {"email_verified": True, "is_service_account": True},
        {"email_verified": False},
    ):
        with pytest.raises(AuthenticationRefused) as caught:
            hooks.may_authenticate(user)
        messages.add(caught.value.message)

    assert len(messages) == 1


def test_a_missing_flag_reads_as_unverified(hooks: CarModPickerIdentityHooks) -> None:
    """A record carrying no flags at all is refused, which is the failing safe direction."""
    from webbpulse.identity import AuthenticationRefused

    with pytest.raises(AuthenticationRefused):
        hooks.may_authenticate({})


@pytest.mark.parametrize(
    ("flags", "roles"),
    [
        ({}, []),
        ({"is_admin": True}, ["admin"]),
        ({"is_superuser": True}, ["superuser"]),
        ({"is_superuser": True, "is_admin": True}, ["superuser", "admin"]),
    ],
    ids=["none", "admin", "superuser", "both"],
)
def test_claims_for_maps_the_two_boolean_columns_onto_roles(
    hooks: CarModPickerIdentityHooks, flags: dict[str, Any], roles: list[str]
) -> None:
    """The two boolean columns map onto one ordered roles array.

    That is the contract every other domain authorises off.
    """
    claims = hooks.claims_for({"username": "someone", **flags})

    assert claims["roles"] == roles


def test_claims_for_carries_the_username(hooks: CarModPickerIdentityHooks) -> None:
    """The username is a required claim.

    The frontend and the authorizer both pass it through.
    """
    assert hooks.claims_for({"username": "tyler"})["username"] == "tyler"


def test_load_user_by_id_round_trips_a_created_user(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A created user round trips, with the id as a string.

    The package puts it straight into a JSON claim.
    """
    created = hooks.create_user(email="round@example.com", attributes={"username": "round"})

    loaded = hooks.load_user_by_id(created["id"])

    assert loaded is not None
    assert loaded["id"] == created["id"]
    assert isinstance(loaded["id"], str)


def test_load_user_by_email_finds_the_same_record(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The email index is how every login begins."""
    created = hooks.create_user(email="byemail@example.com", attributes={"username": "byemail"})

    loaded = hooks.load_user_by_email("byemail@example.com")

    assert loaded is not None
    assert loaded["id"] == created["id"]


def test_load_user_by_id_answers_none_for_an_unknown_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unknown id answers None."""
    assert hooks.load_user_by_id(str(uuid4())) is None


def test_load_user_by_id_answers_none_for_a_value_that_is_not_an_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unparseable subject answers None rather than raising.

    So a malformed token is a 401 rather than a 500.
    """
    assert hooks.load_user_by_id("not-a-uuid") is None


def test_load_user_by_email_answers_none_for_an_unknown_address(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unknown address answers None."""
    assert hooks.load_user_by_email("nobody@example.com") is None


def test_load_user_by_email_finds_a_user_by_username(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A value without an `@` is a username, which the login form also accepts."""
    created = hooks.create_user(email="byname@example.com", attributes={"username": "byname"})

    loaded = hooks.load_user_by_email("byname")

    assert loaded is not None
    assert loaded["id"] == created["id"]


def test_load_user_by_email_matches_a_username_case_insensitively(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The username index is keyed on the lowercased value, so casing never matters."""
    created = hooks.create_user(email="mixed@example.com", attributes={"username": "MixedCase"})

    loaded = hooks.load_user_by_email("mIXEDcASE")

    assert loaded is not None
    assert loaded["id"] == created["id"]


def test_load_user_by_email_answers_none_for_an_unknown_username(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unknown username answers None rather than falling back to the email index."""
    assert hooks.load_user_by_email("nobody") is None


def test_load_user_by_email_falls_back_to_the_username_index_for_a_value_with_an_at(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """Two production accounts have a username that is itself an address.

    A value containing `@` that matches no row on the email index is still a
    real username, so the lookup has to try the username index as well rather
    than treating the `@` as proof the value was an address.
    """
    created = hooks.create_user(
        email="mailbox@example.com",
        attributes={"username": "someone@elsewhere.test"},
    )

    loaded = hooks.load_user_by_email("someone@elsewhere.test")

    assert loaded is not None
    assert loaded["id"] == created["id"]


def test_load_user_by_email_prefers_the_email_index_for_a_value_with_an_at(
    hooks: CarModPickerIdentityHooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An address that matches on the email index never reaches the username index.

    The fallback is a second query, so this pins it as a fallback rather than a
    pair of lookups every login pays for.
    """
    from app.common.db.dynamo.users import UserRepository

    created = hooks.create_user(email="preferred@example.com", attributes={"username": "preferred"})

    def refuse(self: UserRepository, username: str) -> None:
        """Fail the test if the username index is consulted."""
        msg = f"the username index was queried for {username!r}"
        raise AssertionError(msg)

    monkeypatch.setattr(UserRepository, "get_by_username", refuse)

    loaded = hooks.load_user_by_email("preferred@example.com")

    assert loaded is not None
    assert loaded["id"] == created["id"]


def test_load_user_by_email_answers_none_for_an_unknown_value_with_an_at(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A value with an `@` that matches neither index answers None."""
    assert hooks.load_user_by_email("nobody@nowhere.test") is None


def test_create_user_derives_a_username_from_the_address(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A username is derived from the local part.

    The package's register flow supplies only an email and this product requires one.
    """
    created = hooks.create_user(email="derived@example.com", attributes={})

    assert created["username"] == "derived"


def test_create_user_prefers_a_supplied_username(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A caller that knows the username is not overridden by the derivation."""
    created = hooks.create_user(email="supplied@example.com", attributes={"username": "chosen"})

    assert created["username"] == "chosen"


def test_create_user_writes_the_address_it_was_given(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The email argument wins over the attributes mapping.

    So a registration cannot claim an address it never proved.
    """
    created = hooks.create_user(
        email="actual@example.com",
        attributes={"email": "spoofed@example.com"},
    )

    assert created["email"] == "actual@example.com"


def test_create_user_accepts_the_verified_attribute(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The ephemeral e2e flow always passes `email_verified` true.

    So the row is created already verified and no mail has to be collected for a run to sign in.
    """
    created = hooks.create_user(
        email="verified@example.com",
        attributes={"username": "verified", "email_verified": True},
    )

    assert created["email_verified"] is True


@pytest.mark.parametrize(
    ("attribute", "value"),
    [
        ("is_superuser", True),
        ("is_admin", True),
        ("is_service_account", True),
        ("subscription_tier", "premium"),
        ("stripe_customer_id", "cus_x"),
    ],
)
def test_create_user_drops_privileged_attributes(
    hooks: CarModPickerIdentityHooks,
    attribute: str,
    value: Any,
) -> None:
    """A registration cannot grant itself a role, a tier or a billing link."""
    created = hooks.create_user(
        email=f"{attribute.replace('_', '')}@example.com",
        attributes={"username": f"priv{attribute.replace('_', '')}", attribute: value},
    )

    stored = hooks.load_user_by_id(str(created["id"]))
    assert stored is not None
    assert stored[attribute] == User.model_fields[attribute].default


def test_delete_user_removes_the_row_and_reports_it(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The hook the ephemeral e2e teardown calls removes the users row.

    True says one was there.
    """
    created = hooks.create_user(email="ephemeral@example.com", attributes={"username": "ephemeral"})

    assert hooks.delete_user(created["id"]) is True
    assert hooks.load_user_by_id(created["id"]) is None


def test_delete_user_releases_the_username_and_email_reservations(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A deleted address can be claimed again.

    That is what lets successive runs reuse a worker's address without colliding on a leftover
    reservation.
    """
    created = hooks.create_user(email="reused@example.com", attributes={"username": "reused"})
    hooks.delete_user(created["id"])

    recreated = hooks.create_user(email="reused@example.com", attributes={"username": "reused"})

    assert recreated["id"] != created["id"]


def test_delete_user_answers_false_for_an_unknown_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An already-cleaned run retries its teardown.

    So a missing row is False rather than an error.
    """
    assert hooks.delete_user(str(uuid4())) is False


def test_delete_user_answers_false_for_a_value_that_is_not_an_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unparseable id answers False rather than raising.

    This matches how the other lookups treat a subject this service never minted.
    """
    assert hooks.delete_user("not-a-uuid") is False


def test_create_user_refuses_to_carry_a_password_across_the_seam(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A hashed password in the attributes is dropped.

    The package owns credentials and a second copy would never be rotated.
    """
    created = hooks.create_user(
        email="nopass@example.com",
        attributes={"username": "nopass", "hashed_password": "$2b$12$notreal"},
    )

    assert "hashed_password" not in created
    assert "totp_secret" not in created


def test_create_user_ignores_a_supplied_id(hooks: CarModPickerIdentityHooks) -> None:
    """The repository mints its own time ordered id, so a supplied one is ignored."""
    chosen = str(uuid4())

    created = hooks.create_user(email="ownid@example.com", attributes={"username": "ownid", "id": chosen})

    assert created["id"] != chosen


def test_create_user_is_transactional_on_the_unique_attributes(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A duplicate username rolls the whole registration back.

    So a collision cannot leave a half created account.
    """
    from app.common.db.dynamo.users import UniqueAttributeTaken

    hooks.create_user(email="first@example.com", attributes={"username": "taken"})

    with pytest.raises(UniqueAttributeTaken):
        hooks.create_user(email="second@example.com", attributes={"username": "taken"})

    assert hooks.load_user_by_email("second@example.com") is None


def test_mark_email_verified_flips_the_flag_may_authenticate_reads(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """Verification flips the same flag may_authenticate reads.

    So a confirmed link actually lets the user in.
    """
    from webbpulse.identity import AuthenticationRefused

    created = hooks.create_user(email="verify@example.com", attributes={"username": "verify"})
    with pytest.raises(AuthenticationRefused):
        hooks.may_authenticate(created)

    hooks.mark_email_verified(created["id"])

    reloaded = hooks.load_user_by_id(created["id"])
    assert reloaded is not None
    assert hooks.may_authenticate(reloaded) is None


def test_mark_email_verified_raises_for_an_unknown_user(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A consumed link naming no user raises rather than reporting success."""
    with pytest.raises(ValueError, match="mark_email_verified found no user with"):
        hooks.mark_email_verified(str(uuid4()))


def test_mark_email_verified_raises_for_a_value_that_is_not_an_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A write whose target cannot be parsed raises, unlike the loaders.

    That is a bug in the caller.
    """
    with pytest.raises(ValueError, match="mark_email_verified was given"):
        hooks.mark_email_verified("not-a-uuid")


def test_has_other_sign_in_method_is_false_for_a_user_with_nothing(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """A freshly created user has no password, no passkey and no link."""
    created = hooks.create_user(email="bare@example.com", attributes={"username": "bare"})

    assert hooks.has_other_sign_in_method(created["id"]) is False


def test_a_legacy_password_no_longer_counts(hooks: CarModPickerIdentityHooks) -> None:
    """A stale `hashed_password` attribute on a row is not a sign-in method.

    Row 5 asserted the opposite, and correctly: `users.hashed_password` was how
    every account created before that row signed in, and it stayed a live method
    until row 7's migration copied it into the package's `credentials` table.

    Row 13 finished that. The password check is out of
    `has_other_sign_in_method` because every password that could be migrated was
    migrated in row 7, and the package's own `credentials` row is already
    counted by `OAuthService.unlink` itself. Rows written before row 7 may still
    carry the attribute until `backend/scripts/clear_legacy_credentials.py`
    runs, and `extra="ignore"` on `DynamoModel` means such a row still loads;
    this test is what says a leftover attribute cannot resurrect a sign-in
    method that no code path can use.

    Written as a raw item rather than through the model, because the model no
    longer has the field to set.
    """
    user = _users(hooks).create_user(_user())
    _put_raw_attribute(str(user.id), "hashed_password", "$2b$12$notreal")

    assert hooks.has_other_sign_in_method(str(user.id)) is False


def test_a_passkey_counts(hooks: CarModPickerIdentityHooks, dynamo_tables: Any) -> None:
    """Any row in `webauthn_credentials` is a way in that does not need a password."""
    from app.common.db.dynamo.users import WebAuthnCredential, WebAuthnCredentialRepository

    user = _users(hooks).create_user(_user())
    WebAuthnCredentialRepository().create(
        WebAuthnCredential(
            user_id=user.id,
            credential_id=b"credential-id",
            public_key=b"public-key",
            nickname="a passkey",
        )
    )

    assert hooks.has_other_sign_in_method(str(user.id)) is True


def test_a_legacy_google_link_counts(hooks: CarModPickerIdentityHooks, dynamo_tables: Any) -> None:
    """CarModPicker's own Google flow is still mounted and still signs people in."""
    from app.common.db.dynamo.users import OAuthAccount, OAuthAccountRepository

    user = _users(hooks).create_user(_user())
    OAuthAccountRepository().create(OAuthAccount(user_id=user.id, provider="google", provider_account_id="12345"))

    assert hooks.has_other_sign_in_method(str(user.id)) is True


def test_a_totp_factor_does_not_count(hooks: CarModPickerIdentityHooks) -> None:
    """A second factor is not a sign in method.

    Counting it would let the package remove the last real one.
    """
    user = _users(hooks).create_user(_user(totp_enabled=True, totp_secret="JBSWY3DPEHPK3PXP"))

    assert hooks.has_other_sign_in_method(str(user.id)) is False


def test_has_other_sign_in_method_is_false_for_an_unknown_user(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unknown user reports no alternative sign in method."""
    assert hooks.has_other_sign_in_method(str(uuid4())) is False


def test_has_other_sign_in_method_is_false_for_a_value_that_is_not_an_id(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """An unparseable id reports no alternative method.

    That makes the package refuse the removal.
    """
    assert hooks.has_other_sign_in_method("not-a-uuid") is False


def test_on_user_created_does_nothing_and_says_so(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """Registration runs no side effect here, asserted so one cannot be added unnoticed."""
    assert hooks.on_user_created({"id": "whatever"}, "register") is None


def test_user_repository_hands_back_this_products_users_table(
    hooks: CarModPickerIdentityHooks,
) -> None:
    """The hook hands back this product's own users repository.

    That is where the ownership convention is stated.
    """
    from app.common.db.dynamo.users import UserRepository

    assert isinstance(hooks.user_repository(), UserRepository)


def test_without_an_issuer_the_identity_app_is_exactly_what_row_four_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no issuer set the identity application is unchanged.

    That keeps the route contract, the per domain counts and the OpenAPI snapshot valid.
    """
    from app.common.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "IDENTITY_ISSUER", "")

    from app.domains.identity.entrypoint import build_app

    paths = {path for _, path in _pairs(build_app())}

    assert "/api/auth/.well-known/openid-configuration" not in paths
    assert "/api/auth/login" not in paths
    assert not any(path.startswith("/api/auth") for path in paths)


def test_with_an_issuer_every_package_route_is_mounted(identity_app: Any) -> None:
    """With an issuer set every package route is mounted at its public path.

    That includes the email ceremony routes the sender enables.
    """
    served = _pairs(identity_app)

    missing = [pair for pair in PACKAGE_PATHS if pair not in served]

    assert missing == []


def test_the_router_is_mounted_with_no_prefix_of_this_repositorys_own(
    identity_app: Any,
) -> None:
    """The router is mounted with no prefix of this repository's own.

    The package already places every route under the issuer's path.
    """
    from webbpulse.identity import identity_prefix

    from app.common.core.config import settings as app_settings
    from app.domains.identity.package_glue import build_identity_settings

    assert identity_prefix(build_identity_settings(app_settings)) == "/api/auth"

    doubled = [path for _, path in _pairs(identity_app) if path.startswith("/api/api")]
    assert doubled == []


def test_the_issuers_path_is_where_the_routes_land(identity_app: Any) -> None:
    """Every package route sits under the issuer's path and nowhere else.

    So the discovery document and the served paths cannot disagree.
    """
    from urllib.parse import urlparse

    prefix = urlparse(ISSUER).path

    served = _pairs(identity_app)
    for method, path in PACKAGE_PATHS:
        assert (method, path) in served
        assert path.startswith(prefix)


def test_the_package_answers_the_two_former_collisions(identity_app: Any) -> None:
    """Two paths once existed on both sides. Row 13 left one declaration of each.

    Through row 12 `composition/domains.py` loaded the legacy routers and
    `wiring.py` included the package router after them, and FastAPI keeps the
    first match, so the legacy handler answered both. That ordering was what
    made row 5 additive. Row 13 deleted the legacy routers, so the package now
    answers both, and it answers them at the same two paths the frontend was
    already calling.

    Asserted on the winning endpoint's module rather than on a route count, so
    that re-introducing a local declaration under `/api/auth` fails here rather
    than silently shadowing the package on a live path.
    """
    winners: dict[tuple[str, str], Any] = {}
    for route in _effective_routes(identity_app):
        path = getattr(route, "path", None)
        if path is None:
            continue
        for method in getattr(route, "methods", None) or []:
            winners.setdefault((method, path), getattr(route, "endpoint", None))

    for pair in COLLISIONS:
        endpoint = winners[pair]
        assert endpoint is not None
        assert endpoint.__module__.startswith("webbpulse.identity"), (
            f"{pair} is answered by {endpoint.__module__}, not the package router"
        )


def test_no_route_under_the_identity_prefix_is_this_repositorys_own(identity_app: Any) -> None:
    """The whole point of row 13, stated once as a sweep.

    Row 10's two extension routes are the deliberate exception: they are
    CarModPicker's own, they live under `/api/auth` because that is where the
    gateway already routes, and `tests/test_identity_row10.py` owns them. Every
    other path under the prefix must come from the package.
    """
    from tests.domains.identity.test_identity_row10 import EXTENSION_PATHS

    extension_paths = {path for _, path in EXTENSION_PATHS}

    offenders = []
    for route in _effective_routes(identity_app):
        path = getattr(route, "path", None)
        if not isinstance(path, str) or not path.startswith("/api/auth"):
            continue
        if path in extension_paths:
            continue
        endpoint = getattr(route, "endpoint", None)
        module = getattr(endpoint, "__module__", "")
        if not module.startswith("webbpulse.identity"):
            offenders.append((path, module))

    assert offenders == []


def test_the_legacy_auth_surface_is_gone(identity_app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The twenty-four legacy `/api/auth` routes no longer exist, mounted or not.

    Through row 12 this test asserted the opposite: that every legacy route
    survived the mount, which was the strong form of "the legacy CMP auth routes
    must keep working in this row". Row 13 is the row that stops being true, so
    the assertion is inverted rather than deleted. Keeping it inverted is what
    catches a revert of the router deletion that leaves the rest of row 13 in
    place.

    Asserted with the issuer unset as well as set, because an unmounted identity
    application is where a resurrected legacy router would be easiest to miss.
    """
    from app.common.core.config import settings as app_settings
    from tests.domains.identity.test_identity_row10 import EXTENSION_PATHS

    extension_paths = {path for _, path in EXTENSION_PATHS}

    with_package = {pair for pair in _pairs(identity_app) if pair[1].startswith("/api/auth")}
    assert all(pair in PACKAGE_PATHS or pair[1] in extension_paths for pair in with_package)

    monkeypatch.setattr(app_settings, "IDENTITY_ISSUER", "")
    from app.domains.identity.entrypoint import build_app

    without_package = {pair for pair in _pairs(build_app()) if pair[1].startswith("/api/auth")}

    assert without_package == set()


def test_the_mount_adds_exactly_the_package_routes_and_nothing_else(
    identity_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mount adds exactly the new package routes, the two extension routes and the stream pass-through route.

    They are pinned as a difference so unrelated additions elsewhere do not fail it.
    """
    from app.common.core.config import settings as app_settings
    from tests.domains.identity.test_identity_row10 import EXTENSION_PATHS

    with_package = _pairs(identity_app)

    monkeypatch.setattr(app_settings, "IDENTITY_ISSUER", "")
    from app.domains.identity.entrypoint import build_app

    added = with_package - _pairs(build_app())

    assert added == set(PACKAGE_PATHS) | set(EXTENSION_PATHS) | set(PASS_THROUGH_PATHS)


def test_the_stream_pass_through_route_is_mounted_outside_the_issuer_prefix(
    identity_app: Any,
) -> None:
    """The purge route the users table stream reaches sits at the adapter's pass-through path.

    That path is absolute and deliberately outside the issuer prefix.

    Terraform sets `AWS_LWA_PASS_THROUGH_PATH` and `IDENTITY_EVENTS_PATH` to the same
    value, so a route under `/api/auth` here would be one the adapter never posts to and
    the purge would silently never run.
    """
    served = _pairs(identity_app)

    for pair in PASS_THROUGH_PATHS:
        assert pair in served
        assert not pair[1].startswith("/api/auth")


def test_the_settings_are_read_from_the_environment_and_not_passed_in(
    identity_env: None,
) -> None:
    """The package reads its settings from the environment itself.

    So a Terraform rename surfaces as a wrong value rather than a missing argument.
    """
    from app.common.core.config import settings as app_settings
    from app.domains.identity.package_glue import build_identity_settings

    identity_settings = build_identity_settings(app_settings)

    assert identity_settings.issuer == ISSUER
    assert identity_settings.audience == AUDIENCE
    assert identity_settings.signing_key_arns == [KEY_ARN]
    assert identity_settings.data_key_arn == DATA_KEY_ARN


def test_no_oauth_route_is_mounted(identity_app: Any) -> None:
    """The package's OAuth routes stay unmounted because no store is supplied for tables that do not exist.

    This product's own Google flow is untouched.
    """
    served = {path for _, path in _pairs(identity_app)}

    assert "/api/auth/oauth/authorize" not in served
    assert "/api/auth/oauth/callback" not in served
    assert "/api/auth/oauth/google" not in served


def test_building_the_router_opens_no_network_connection(identity_app: Any) -> None:
    """Building the router opens no network connection.

    The fixture enforces this by refusing every unexpected client.
    """
    assert identity_app is not None


@pytest.fixture
def identity_tables(dynamo_tables: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Every table the identity package's stores use, alongside this product's own.

    The tables are created in the region the stores resolve from the environment.

    Args:
        dynamo_tables: The moto resource holding this product's tables.
        monkeypatch: Pins the default region to the one the tables live in.

    Returns:
        The same moto resource.
    """
    from webbpulse.dynamodb import create_tables
    from webbpulse.identity.storage import TABLES as IDENTITY_TABLES

    from app.common.core.config import settings as app_settings

    monkeypatch.setenv("AWS_DEFAULT_REGION", app_settings.AWS_REGION)
    existing = set(dynamo_tables.meta.client.list_tables()["TableNames"])
    prefix = app_settings.dynamodb_table_prefix
    missing = tuple(spec for spec in IDENTITY_TABLES if spec.table_name(prefix) not in existing)
    create_tables(dynamo_tables.meta.client, missing, prefix, wait=False, allow_aws=True)
    return dynamo_tables


def test_registering_a_taken_email_answers_exactly_as_a_new_one(identity_tables: Any, identity_app: Any) -> None:
    """With verification required, a taken address gets the same 403 as a new one.

    So registration cannot be used to probe which addresses have an account (SEC-52).
    """
    from fastapi.testclient import TestClient

    client = TestClient(identity_app)
    taken = f"taken-{uuid4().hex[:8]}@example.com"
    body = {"password": "a-long-enough-password-1"}

    first = client.post("/api/auth/register", json={**body, "email": taken})
    fresh = client.post("/api/auth/register", json={**body, "email": f"fresh-{uuid4().hex[:8]}@example.com"})
    again = client.post("/api/auth/register", json={**body, "email": taken})

    assert first.status_code == fresh.status_code == again.status_code == 403
    fresh_body = {key: value for key, value in fresh.json().items() if key != "request_id"}
    again_body = {key: value for key, value in again.json().items() if key != "request_id"}
    assert fresh_body == again_body
    assert again_body["error_code"] == "EMAIL_VERIFICATION_REQUIRED"
    assert "registered" not in again.text


def _without_request_id(response: Any) -> dict[str, Any]:
    """A response body with the per-request id removed, so two answers can be compared."""
    return {key: value for key, value in response.json().items() if key != "request_id"}


def test_registration_answers_503_for_any_address_when_the_email_fails(
    identity_tables: Any, identity_app: Any, fake_ses: FakeSes
) -> None:
    """A failed verification email is reported, in the same words for a taken address."""
    from fastapi.testclient import TestClient

    client = TestClient(identity_app)
    taken = f"taken-{uuid4().hex[:8]}@example.com"
    body = {"password": "a-long-enough-password-1"}
    assert client.post("/api/auth/register", json={**body, "email": taken}).status_code == 403

    fake_ses.failing = True
    fresh = client.post("/api/auth/register", json={**body, "email": f"fresh-{uuid4().hex[:8]}@example.com"})
    again = client.post("/api/auth/register", json={**body, "email": taken})

    assert fresh.status_code == again.status_code == 503
    assert _without_request_id(fresh) == _without_request_id(again)
    assert fresh.json()["error_code"] == "EMAIL_UNAVAILABLE"


@pytest.mark.parametrize("path", ["/api/auth/verify-email", "/api/auth/reset"])
def test_resend_and_reset_answer_200_for_any_address_when_the_email_fails(
    identity_tables: Any, identity_app: Any, fake_ses: FakeSes, path: str
) -> None:
    """A failed send is invisible to the caller, so it cannot reveal which addresses exist."""
    from fastapi.testclient import TestClient

    client = TestClient(identity_app)
    known = f"known-{uuid4().hex[:8]}@example.com"
    client.post("/api/auth/register", json={"email": known, "password": "a-long-enough-password-1"})

    fake_ses.recipients.clear()
    fake_ses.failing = True
    for_known = client.post(path, json={"email": known})
    for_unknown = client.post(path, json={"email": f"unknown-{uuid4().hex[:8]}@example.com"})

    assert for_known.status_code == for_unknown.status_code == 200
    assert _without_request_id(for_known) == _without_request_id(for_unknown)
    assert fake_ses.recipients == [known]


def _events(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The `event` names logged so far."""
    return [str(getattr(record, "event", "")) for record in caplog.records]


def test_registering_at_a_reserved_address_never_reaches_ses_or_counts_as_sent(
    identity_tables: Any, identity_app: Any, fake_ses: FakeSes, caplog: pytest.LogCaptureFixture
) -> None:
    """The deployed suite's sign-up still succeeds where SES refuses its undeliverable address.

    No event may claim the mail was sent, since the sign-up counts read those events.
    """
    from fastapi.testclient import TestClient

    fake_ses.failing = True
    with caplog.at_level(logging.INFO):
        response = TestClient(identity_app).post(
            "/api/auth/register",
            json={"email": f"e2e-{uuid4().hex[:8]}@e2e.invalid", "password": "a-long-enough-password-1"},
        )

    assert response.status_code == 403
    assert response.json()["error_code"] == "EMAIL_VERIFICATION_REQUIRED"
    assert fake_ses.recipients == []
    assert "email.skipped_reserved_recipient" in _events(caplog)
    assert "email.verification_sent" not in _events(caplog)


def test_a_delivered_sign_up_after_a_skipped_one_still_counts_as_sent(
    identity_tables: Any, identity_app: Any, fake_ses: FakeSes, caplog: pytest.LogCaptureFixture
) -> None:
    """A skip hides only its own event, never the next person's."""
    from fastapi.testclient import TestClient

    client = TestClient(identity_app)
    with caplog.at_level(logging.INFO):
        for domain in ("e2e.invalid", "example.com"):
            client.post(
                "/api/auth/register",
                json={"email": f"e2e-{uuid4().hex[:8]}@{domain}", "password": "a-long-enough-password-1"},
            )

    assert _events(caplog).count("email.verification_sent") == 1
    assert len(fake_ses.recipients) == 1


def test_a_failed_sign_up_email_is_not_logged_as_sent(
    identity_tables: Any, identity_app: Any, fake_ses: FakeSes, caplog: pytest.LogCaptureFixture
) -> None:
    """`email.verification_sent` means SES accepted the message."""
    from fastapi.testclient import TestClient

    fake_ses.failing = True
    with caplog.at_level(logging.INFO):
        TestClient(identity_app).post(
            "/api/auth/register",
            json={"email": f"real-{uuid4().hex[:8]}@example.com", "password": "a-long-enough-password-1"},
        )

    assert "email.send_failed" in _events(caplog)
    assert "email.verification_sent" not in _events(caplog)
