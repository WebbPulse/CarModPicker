"""Proves a person whose verification link expired can get another and sign in.

CAR-184 mails links that last a day, so this is the way back in for anyone who opens
theirs late.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from webbpulse.dynamodb import create_tables
from webbpulse.identity import dynamo_stores
from webbpulse.identity.storage import TABLES as IDENTITY_TABLES
from webbpulse.identity.storage import USERS_TABLE, CredentialRecord
from webbpulse.identity.verification import LinkService
from webbpulse.security import hash_password
from webbpulse.testing import FakeKms

from app.common.core.config import settings as app_settings
from app.common.db.dynamo import client as dynamo_client
from app.domains.identity.identity_hooks import CarModPickerIdentityHooks
from app.domains.identity.package_glue import build_identity_settings
from tests.domains.identity.test_identity_row5 import identity_env, private_key

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric import rsa

__all__ = ["identity_env", "private_key"]

PASSWORD = "a-Long-enough-passphrase-41"
TOKEN = re.compile(r"verify-email\?token=([\w.~%-]+)")


class RecordingSes:
    """An SES v2 client that keeps each message's text."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        self.texts: list[str] = []

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        """Accept a message.

        Args:
            **kwargs: The `SendEmail` request.

        Returns:
            The `SendEmail` answer.
        """
        self.texts.append(kwargs["Content"]["Simple"]["Body"]["Text"]["Data"])
        return {"MessageId": f"m-{len(self.texts)}"}


@pytest.mark.usefixtures("identity_env", "dynamo_tables")
def test_an_expired_link_can_be_replaced_and_finishes_sign_up(
    private_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The late link is refused, the page's request mails another, and that one lets them in."""
    import boto3

    monkeypatch.setenv("AWS_REGION", app_settings.AWS_REGION)
    monkeypatch.setenv("AWS_DEFAULT_REGION", app_settings.AWS_REGION)
    ses = RecordingSes()
    clients: dict[str, Any] = {"kms": FakeKms(private_key), "sesv2": ses}
    prefix = app_settings.dynamodb_table_prefix
    specs = tuple(spec for spec in IDENTITY_TABLES if spec.logical_name != USERS_TABLE)
    create_tables(dynamo_client.get_resource().meta.client, specs, prefix, wait=False, allow_aws=True)
    monkeypatch.setattr(boto3, "client", lambda service, *args, **kwargs: clients[service])
    from app.domains.identity.entrypoint import build_app

    email = "late-reader@example.com"
    user = CarModPickerIdentityHooks().create_user(email=email, attributes={"username": "late-reader"})
    stores = dynamo_stores(prefix)
    assert stores.credentials is not None
    assert stores.identity_tokens is not None
    stores.credentials.put(
        CredentialRecord(user_id=str(user["id"]), credential_type="password", secret=hash_password(PASSWORD))
    )
    links = LinkService(build_identity_settings(app_settings), stores.identity_tokens)
    late = links.issue(
        str(user["id"]), "verify_email", attributes={"email": email}, now=datetime.now(UTC) - timedelta(hours=25)
    ).token

    with TestClient(build_app(), base_url="https://api.staging.carmodpicker.com") as client:
        credentials = {"email": email, "password": PASSWORD}
        assert client.post("/api/auth/login", json=credentials).status_code == 401
        assert client.post("/api/auth/verify-email/confirm", json={"token": late}).status_code == 400
        assert ses.texts == []

        assert client.post("/api/auth/verify-email", json={"email": email}).status_code == 200
        found = TOKEN.search(ses.texts[0])
        assert found is not None

        assert client.post("/api/auth/verify-email/confirm", json={"token": found[1]}).status_code == 200
        assert client.post("/api/auth/login", json=credentials).status_code == 200
