"""Identity mail to the e2e suite's reserved addresses is skipped, and nothing else is."""

from __future__ import annotations

import logging

import pytest
from webbpulse.identity.email import EmailMessage, EmailSendFailed, RecordingEmailSender

from app.domains.identity.undeliverable_mail import SKIPPED_MESSAGE_ID, skip_ephemeral_recipients


def _message(to: str) -> EmailMessage:
    """A minimal message to one recipient."""
    return EmailMessage(to=to, subject="Confirm your address", text="Hello", html="<p>Hello</p>")


def test_an_ephemeral_recipient_is_skipped_without_logging_the_address(caplog: pytest.LogCaptureFixture) -> None:
    """The send is reported as done, and the log line names no address."""
    recording = RecordingEmailSender(fail=True)
    sender = skip_ephemeral_recipients(recording)
    assert sender is not None

    with caplog.at_level(logging.INFO):
        assert sender.send(_message("e2e-run-1@e2e.invalid")) == SKIPPED_MESSAGE_ID

    assert recording.sent == []
    assert "email.ephemeral_skipped" in [getattr(record, "event", None) for record in caplog.records]
    assert "e2e-run-1" not in caplog.text


@pytest.mark.parametrize(
    "address",
    ["driver@example.com", "driver@e2e.invalid", "e2e-run-1@example.com", "e2e-run-1@e2e.invalid.example.com"],
)
def test_every_other_recipient_is_sent_to(address: str) -> None:
    """Only the exact reserved form is skipped, so no real address can lose its mail."""
    recording = RecordingEmailSender()
    sender = skip_ephemeral_recipients(recording)
    assert sender is not None

    sender.send(_message(address))

    assert [message.to for message in recording.sent] == [address]


def test_a_refused_send_still_raises() -> None:
    """A provider failure for a real recipient reaches the flow unchanged."""
    sender = skip_ephemeral_recipients(RecordingEmailSender(fail=True))
    assert sender is not None

    with pytest.raises(EmailSendFailed):
        sender.send(_message("driver@example.com"))


def test_an_environment_without_a_sender_still_has_none() -> None:
    """The router declares no email route when there is no sender to wrap."""
    assert skip_ephemeral_recipients(None) is None
