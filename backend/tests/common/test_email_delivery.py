"""The shared email seam: the brand, the capped sender and the library's never-raise send."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from botocore.exceptions import ClientError
from webbpulse.email_cap import EmailSendCap
from webbpulse.email_layout import Heading, Paragraph
from webbpulse.identity.email import (
    CappedEmailSender,
    EmailMessage,
    EmailSender,
    RecordingEmailSender,
    build_email_sender,
    deliver,
)

from app.common.core.config import settings
from app.common.email import (
    CONFIGURATION_SET,
    EMAIL_CAP_POLICY,
    email_sender,
    render,
    reset_email_sender,
    sender_settings,
)


class FakeSesClient:
    """An SES v2 client that records every request."""

    def __init__(self) -> None:
        """Start with no requests recorded."""
        self.requests: list[dict[str, Any]] = []

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        """Record the request and return a fake message id."""
        self.requests.append(kwargs)
        return {"MessageId": f"fake-{len(self.requests)}"}


class RefusingSesClient:
    """An SES v2 client that refuses every send the way SES does in the sandbox."""

    def __init__(self, address: str) -> None:
        """Quote `address` in every refusal, as SES's own message does."""
        self.address = address

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        """Raise the `MessageRejected` refusal SES answers for an unverified recipient."""
        del kwargs
        raise ClientError(
            {
                "Error": {
                    "Code": "MessageRejected",
                    "Message": f"Email address is not verified. The following identities failed: {self.address}",
                }
            },
            "SendEmail",
        )


class ExplodingSender(EmailSender):
    """A sender that fails with something other than `EmailSendFailed`."""

    def send(self, message: EmailMessage) -> str:
        """Raise an error no SES wrapper translated."""
        msg = f"connection reset while mailing {message.to}"
        raise RuntimeError(msg)


def _capped_sender(client: Any) -> EmailSender:
    """The product's composition over `client`, counted against moto's DynamoDB cap."""
    cap = EmailSendCap(EMAIL_CAP_POLICY, prefix=settings.dynamodb_table_prefix, region_name="us-east-1")
    sender = build_email_sender(sender_settings(), client=client, cap=cap)
    assert sender is not None
    return sender


@pytest.fixture(autouse=True)
def _fresh_sender() -> Iterator[None]:
    """Resolve the sender from settings in every test, whatever the last one injected."""
    reset_email_sender()
    yield
    reset_email_sender()


def _message(to: str = "driver@example.com") -> EmailMessage:
    """A small rendered message."""
    return render(to=to, subject="Hello", blocks=[Heading("Hello"), Paragraph("Body")], tags={"purpose": "test"})


def test_render_uses_the_carmodpicker_brand_on_this_environments_frontend() -> None:
    """The shell carries the product name and a privacy link on the configured frontend."""
    message = _message()

    assert message.to == "driver@example.com"
    assert message.subject == "Hello"
    assert "CarModPicker" in message.html
    assert f"{settings.frontend_base_url}/privacy-policy" in message.html
    assert "Body" in message.text
    assert message.tags == {"purpose": "test"}


def test_render_passes_reply_to_through() -> None:
    """A reply address given to `render` lands on the message, and none is the default."""
    message = render(
        to="driver@example.com",
        subject="Hello",
        blocks=[Paragraph("Body")],
        tags={"purpose": "test"},
        reply_to=("support@example.com",),
    )

    assert message.reply_to == ("support@example.com",)
    assert _message().reply_to == ()


def test_sender_settings_name_the_from_address_and_configuration_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """The library builder reads `EMAIL_FROM` and the transactional configuration set."""
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)

    built = sender_settings()

    assert built.email_from == "alerts@example.com"
    assert built.ses_configuration_set == CONFIGURATION_SET


def test_no_sender_when_email_is_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """A disabled environment has no sender, and a send answers False."""
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False, raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)

    assert email_sender() is None
    assert deliver(email_sender(), _message(), event="test") is False


def test_no_sender_without_a_from_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enabled with no from address is still no sender, rather than a send SES refuses."""
    monkeypatch.setattr(settings, "EMAIL_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "", raising=False)

    assert email_sender() is None


def test_an_enabled_environment_gets_one_capped_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sender is capped and built once per process."""
    monkeypatch.setattr(settings, "EMAIL_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    monkeypatch.setattr(settings, "AWS_REGION", "us-east-1")

    sender = email_sender()

    assert isinstance(sender, CappedEmailSender)
    assert email_sender() is sender


def test_a_reset_drops_the_injected_sender_and_resolves_settings_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """An injected sender wins over a resolved `None`, and a reset reads settings afresh."""
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False, raising=False)
    assert email_sender() is None

    recorder = RecordingEmailSender()
    reset_email_sender(recorder)
    assert email_sender() is recorder

    monkeypatch.setattr(settings, "EMAIL_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    monkeypatch.setattr(settings, "AWS_REGION", "us-east-1")
    reset_email_sender()
    assert isinstance(email_sender(), CappedEmailSender)


def test_deliver_answers_true_when_the_sender_accepts() -> None:
    """An accepted message answers True."""
    recorder = RecordingEmailSender()
    reset_email_sender(recorder)

    assert deliver(email_sender(), _message(), event="test") is True
    assert recorder.last_for("driver@example.com") is not None


def test_deliver_answers_false_instead_of_raising_on_a_refusal() -> None:
    """A provider refusal answers False rather than raising into the caller."""
    reset_email_sender(RecordingEmailSender(fail=True))

    assert deliver(email_sender(), _message(), event="test") is False


def test_the_ses_request_names_the_sender_and_configuration_set(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any
) -> None:
    """The built sender sends from `EMAIL_FROM` through the transactional configuration set."""
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    client = FakeSesClient()
    reset_email_sender(_capped_sender(client))

    assert deliver(email_sender(), _message(), event="test") is True

    request = client.requests[0]
    assert request["FromEmailAddress"] == "alerts@example.com"
    assert request["ConfigurationSetName"] == CONFIGURATION_SET
    assert request["Destination"]["ToAddresses"] == ["driver@example.com"]


def test_the_per_recipient_cap_stops_a_flood_to_one_address(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any
) -> None:
    """Past the daily per-recipient limit a send answers False and never reaches SES."""
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    client = FakeSesClient()
    reset_email_sender(_capped_sender(client))
    limit = EMAIL_CAP_POLICY.standard.per_recipient
    assert limit is not None

    results = [deliver(email_sender(), _message(), event="test") for _ in range(limit + 1)]

    assert results == [True] * limit + [False]
    assert len(client.requests) == limit
    assert deliver(email_sender(), _message("other@example.com"), event="test") is True


def test_no_recipient_address_reaches_the_log(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Sent, capped, refused, failed and disabled sends log the event, never the address (PLAT-188).

    The SES refusal quotes the address in its own message and the unexpected error names it
    in its text, so a log line carrying either exception's message would fail here.
    """
    address = "private.driver@example.com"
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    caplog.set_level("DEBUG")
    reset_email_sender(_capped_sender(FakeSesClient()))
    limit = EMAIL_CAP_POLICY.standard.per_recipient
    assert limit is not None
    for _ in range(limit + 1):
        deliver(email_sender(), _message(address), event="test")
    reset_email_sender(RecordingEmailSender(fail=True))
    deliver(email_sender(), _message(address), event="test")
    reset_email_sender(build_email_sender(sender_settings(), client=RefusingSesClient(address)))
    deliver(email_sender(), _message(address), event="test")
    reset_email_sender(ExplodingSender())
    deliver(email_sender(), _message(address), event="test")
    reset_email_sender()
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False, raising=False)
    deliver(email_sender(), _message(address), event="test")

    assert caplog.records
    for record in caplog.records:
        assert address not in record.getMessage()
        assert all(address not in str(value) for value in vars(record).values())


def test_an_unexpected_sender_error_answers_false_instead_of_raising() -> None:
    """An error that is not `EmailSendFailed` still answers False rather than raising (PLAT-188).

    The product's old `deliver` caught only `EmailSendFailed`, so a transport error the SES
    wrapper did not translate escaped into the price alert consumer and failed its batch.
    """
    reset_email_sender(ExplodingSender())

    assert deliver(email_sender(), _message(), event="test") is False


def test_an_ses_refusal_logs_its_error_code(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused send logs the SES error code, so an operator can tell a sandbox refusal apart."""
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    caplog.set_level("INFO")
    reset_email_sender(_capped_sender(RefusingSesClient("driver@example.com")))

    assert deliver(email_sender(), _message(), event="price_drop_alert") is False

    undelivered = [record for record in caplog.records if record.getMessage() == "An email was not delivered."]
    assert [(vars(record).get("event"), vars(record).get("error_code")) for record in undelivered] == [
        ("price_drop_alert", "MessageRejected")
    ]
