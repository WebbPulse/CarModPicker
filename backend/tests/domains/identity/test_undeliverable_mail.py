"""Identity mail to reserved `.invalid` addresses is skipped, and nothing else is."""

from __future__ import annotations

import logging

import pytest
from webbpulse.identity.email import EmailMessage, EmailSendFailed, RecordingEmailSender

from app.domains.identity.undeliverable_mail import SKIPPED_MESSAGE_ID, skip_reserved_recipients


def _message(to: str) -> EmailMessage:
    """A minimal message to one recipient."""
    return EmailMessage(to=to, subject="Confirm your address", text="Hello", html="<p>Hello</p>")


@pytest.mark.parametrize("address", ["e2e-run-1@e2e.invalid", " E2E-Run-1@E2E.INVALID ", "e2e-run-1@staging.invalid"])
def test_a_reserved_recipient_is_skipped_without_logging_the_address(
    address: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The send is accepted, and its own event names no address."""
    recording = RecordingEmailSender(fail=True)
    sender = skip_reserved_recipients(recording)
    assert sender is not None

    with caplog.at_level(logging.INFO):
        assert sender.send(_message(address)) == SKIPPED_MESSAGE_ID

    assert recording.sent == []
    assert [getattr(record, "event", None) for record in caplog.records] == ["email.skipped_reserved_recipient"]
    assert "e2e-run-1" not in str([vars(record) for record in caplog.records]).lower()


@pytest.mark.parametrize(
    "address",
    ["driver@example.com", "x@invalid.com", "x@foo.invalid.example", "x@notinvalid", "invalid@example.com"],
)
def test_every_other_recipient_is_sent_to(address: str) -> None:
    """Only the last label counts, so a look-alike domain keeps its mail."""
    recording = RecordingEmailSender()
    sender = skip_reserved_recipients(recording)
    assert sender is not None

    sender.send(_message(address))

    assert [message.to for message in recording.sent] == [address]


def test_a_refused_send_still_raises() -> None:
    """A provider failure for a real recipient reaches the flow unchanged."""
    sender = skip_reserved_recipients(RecordingEmailSender(fail=True))
    assert sender is not None

    with pytest.raises(EmailSendFailed):
        sender.send(_message("driver@example.com"))


def test_an_environment_without_a_sender_still_has_none() -> None:
    """The router declares no email route when there is no sender to wrap."""
    assert skip_reserved_recipients(None) is None
