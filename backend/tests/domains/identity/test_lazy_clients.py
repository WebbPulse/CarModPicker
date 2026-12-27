"""Tests for the identity clients that are built on first use rather than at cold start."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from app.domains.identity.lazy_clients import LazyClient, LazyKmsClient, LazySesV2Client, lazy_signing_client

GOOGLE_CLIENT_SECRET = "google-secret"
GITHUB_CLIENT_SECRET = "github-secret"


class RecordingKms:
    """A KMS stand-in that records each call it answers."""

    def __init__(self) -> None:
        """Start with no calls."""
        self.calls: list[str] = []

    def sign(self, *, KeyId: str, Message: bytes, MessageType: str, SigningAlgorithm: str) -> Mapping[str, Any]:  # noqa: N803
        """Answer a signature naming the key."""
        self.calls.append("sign")
        return {"KeyId": KeyId, "Signature": b"sig"}

    def get_public_key(self, *, KeyId: str) -> Mapping[str, Any]:  # noqa: N803
        """Answer a public key naming the key."""
        self.calls.append("get_public_key")
        return {"KeyId": KeyId, "PublicKey": b"public"}

    def decrypt(self, **kwargs: Any) -> Mapping[str, Any]:
        """Answer a decryption, a method the protocol does not name."""
        self.calls.append("decrypt")
        return {"Plaintext": b"data-key"}


def test_the_factory_is_not_called_until_first_use() -> None:
    """Constructing the stand-in builds nothing."""
    built: list[RecordingKms] = []
    client = LazyClient(lambda: built.append(RecordingKms()) or built[-1])

    assert built == []
    assert client.built is False


def test_the_same_client_is_returned_every_time() -> None:
    """The factory runs once, and every later use reaches the same client."""
    built: list[RecordingKms] = []

    def factory() -> RecordingKms:
        """Build and remember one client."""
        built.append(RecordingKms())
        return built[-1]

    client = LazyClient(factory)

    first = client.resolve()
    second = client.resolve()

    assert first is second
    assert len(built) == 1
    assert client.built is True


def test_a_failing_factory_is_retried_on_the_next_use() -> None:
    """A factory that raises is not cached, so the next use builds again."""
    attempts: list[int] = []

    def factory() -> RecordingKms:
        """Fail on the first call only."""
        attempts.append(1)
        if len(attempts) == 1:
            msg = "no credentials yet"
            raise RuntimeError(msg)
        return RecordingKms()

    client = LazyClient(factory)

    with pytest.raises(RuntimeError):
        client.resolve()
    assert isinstance(client.resolve(), RecordingKms)
    assert len(attempts) == 2


def test_the_kms_stand_in_forwards_protocol_and_other_methods() -> None:
    """`sign`, `get_public_key` and an unnamed method such as `decrypt` reach one real client."""
    real = RecordingKms()
    client = LazyKmsClient(lambda: real)

    signed = client.sign(KeyId="key", Message=b"m", MessageType="DIGEST", SigningAlgorithm="RSASSA_PKCS1_V1_5_SHA_256")
    public = client.get_public_key(KeyId="key")
    decrypted = client.decrypt(CiphertextBlob=b"blob")

    assert signed["Signature"] == b"sig"
    assert public["PublicKey"] == b"public"
    assert decrypted["Plaintext"] == b"data-key"
    assert real.calls == ["sign", "get_public_key", "decrypt"]


def test_a_private_attribute_is_not_forwarded() -> None:
    """A dunder or private lookup fails on the stand-in rather than building the client."""
    built: list[RecordingKms] = []
    client = LazyClient(lambda: built.append(RecordingKms()) or built[-1])

    with pytest.raises(AttributeError):
        client._missing  # noqa: B018
    assert built == []


def test_the_ses_stand_in_sends_through_the_real_client() -> None:
    """`send_email` passes its parameters to the client built on that first send."""
    sent: list[dict[str, Any]] = []

    class RecordingSes:
        """An SES stand-in that records each send."""

        def send_email(self, **kwargs: Any) -> Any:
            """Record the send and answer a message id."""
            sent.append(kwargs)
            return {"MessageId": "m-1"}

    client = LazySesV2Client(RecordingSes)

    assert client.send_email(FromEmailAddress="a@example.test") == {"MessageId": "m-1"}
    assert sent == [{"FromEmailAddress": "a@example.test"}]


def test_the_local_signer_is_returned_as_it_is() -> None:
    """The in-process signer costs nothing to build, so it is not wrapped."""
    from webbpulse.identity import IdentitySettings
    from webbpulse.identity.local_signer import LocalSigner

    settings = IdentitySettings.model_construct(signer="local", local_signer_seed="seed", environment="local")

    assert isinstance(lazy_signing_client(settings), LocalSigner)


def test_the_kms_signer_is_wrapped_and_builds_no_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """A KMS signer is a stand-in that has not called `signing_client` yet."""
    from webbpulse.identity import IdentitySettings

    built: list[str] = []
    monkeypatch.setattr("webbpulse.identity.signing_client", lambda settings: built.append("kms") or RecordingKms())
    settings = IdentitySettings.model_construct(signer="kms")

    client = lazy_signing_client(settings)

    assert isinstance(client, LazyKmsClient)
    assert built == []
    client.get_public_key(KeyId="key")
    assert built == ["kms"]


def test_the_oauth_client_secrets_are_not_read_until_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """Building the secrets map reads no app secret; the first lookup reads it once."""
    from app.common.core.config import settings as app_settings
    from app.domains.identity.package_glue import build_oauth_client_secrets

    reads: list[str] = []

    def app_secrets(arn: str, **kwargs: Any) -> dict[str, str]:
        """Answer both client secrets, recording the read."""
        reads.append(arn)
        return {"OAUTH_GOOGLE_CLIENT_SECRET": GOOGLE_CLIENT_SECRET, "OAUTH_GITHUB_CLIENT_SECRET": GITHUB_CLIENT_SECRET}

    monkeypatch.delenv("OAUTH_GOOGLE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("OAUTH_GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("APP_SECRETS_ARN", "arn:aws:secretsmanager:us-west-2:1:secret:app")
    monkeypatch.setattr("webbpulse.security.app_secrets", app_secrets)

    secrets = build_oauth_client_secrets(app_settings)

    assert reads == []
    assert secrets["google"] == GOOGLE_CLIENT_SECRET
    assert secrets["github"] == GITHUB_CLIENT_SECRET
    assert reads == ["arn:aws:secretsmanager:us-west-2:1:secret:app"]
