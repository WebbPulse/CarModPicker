"""The shared email seam: the brand, the capped sender and a send that never raises."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from webbpulse.email_cap import EmailSendCap
from webbpulse.email_layout import Heading, Paragraph
from webbpulse.identity.email import CappedEmailSender, EmailMessage, RecordingEmailSender

from app.common.core.config import settings
from app.common.email import (
    CONFIGURATION_SET,
    EMAIL_CAP_POLICY,
    build_email_sender,
    deliver,
    email_sender,
    render,
    reset_email_sender,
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


def test_no_sender_when_email_is_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """A disabled environment has no sender, and a send answers False."""
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False, raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)

    assert email_sender() is None
    assert deliver(_message(), event="test") is False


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


def test_deliver_answers_true_when_the_sender_accepts() -> None:
    """An accepted message answers True."""
    recorder = RecordingEmailSender()
    reset_email_sender(recorder)

    assert deliver(_message(), event="test") is True
    assert recorder.last_for("driver@example.com") is not None


def test_deliver_answers_false_instead_of_raising_on_a_refusal() -> None:
    """A provider refusal answers False rather than raising into the caller."""
    reset_email_sender(RecordingEmailSender(fail=True))

    assert deliver(_message(), event="test") is False


def test_the_ses_request_names_the_sender_and_configuration_set(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any
) -> None:
    """The built sender sends from `EMAIL_FROM` through the transactional configuration set."""
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    client = FakeSesClient()
    cap = EmailSendCap(EMAIL_CAP_POLICY, prefix=settings.dynamodb_table_prefix, region_name="us-east-1")
    reset_email_sender(build_email_sender(client, cap))

    assert deliver(_message(), event="test") is True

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
    cap = EmailSendCap(EMAIL_CAP_POLICY, prefix=settings.dynamodb_table_prefix, region_name="us-east-1")
    reset_email_sender(build_email_sender(client, cap))
    limit = EMAIL_CAP_POLICY.standard.per_recipient
    assert limit is not None

    results = [deliver(_message(), event="test") for _ in range(limit + 1)]

    assert results == [True] * limit + [False]
    assert len(client.requests) == limit
    assert deliver(_message("other@example.com"), event="test") is True


def test_no_recipient_address_reaches_the_log(
    monkeypatch: pytest.MonkeyPatch, dynamo_tables: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Sent, capped, refused and disabled sends log the event, never the address (PLAT-188)."""
    address = "private.driver@example.com"
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.com", raising=False)
    caplog.set_level("DEBUG")
    cap = EmailSendCap(EMAIL_CAP_POLICY, prefix=settings.dynamodb_table_prefix, region_name="us-east-1")
    reset_email_sender(build_email_sender(FakeSesClient(), cap))
    limit = EMAIL_CAP_POLICY.standard.per_recipient
    assert limit is not None
    for _ in range(limit + 1):
        deliver(_message(address), event="test")
    reset_email_sender(RecordingEmailSender(fail=True))
    deliver(_message(address), event="test")
    reset_email_sender()
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False, raising=False)
    deliver(_message(address), event="test")

    assert caplog.records
    for record in caplog.records:
        assert address not in record.getMessage()
        assert all(address not in str(value) for value in vars(record).values())
