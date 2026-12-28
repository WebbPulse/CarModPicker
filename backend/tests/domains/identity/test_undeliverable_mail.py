"""Identity mail to reserved `.invalid` addresses is skipped, and nothing else is."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest
from webbpulse.identity.email import EmailMessage, EmailSendFailed, RecordingEmailSender

from app.domains.identity.undeliverable_mail import LINK_LOGGER, SKIPPED_MESSAGE_ID, skip_reserved_recipients


def _message(to: str, purpose: str = "verify_email") -> EmailMessage:
    """A minimal message to one recipient."""
    return EmailMessage(
        to=to, subject="Confirm your address", text="Hello", html="<p>Hello</p>", tags={"purpose": purpose}
    )


def _report_sent(user_id: str) -> None:
    """Log what the package logs once a verification email's send returns."""
    logging.getLogger(LINK_LOGGER).info(
        "Identity link mailed.", extra={"event": "email.verification_sent", "user_id": user_id}
    )


def _reported(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The users whose verification email was logged as sent."""
    return [
        str(getattr(record, "user_id", ""))
        for record in caplog.records
        if getattr(record, "event", None) == "email.verification_sent"
    ]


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


def test_back_to_back_sends_lose_only_the_skipped_ones_event(caplog: pytest.LogCaptureFixture) -> None:
    """In one context, a skipped send drops its own event and the real send keeps its event."""
    sender = skip_reserved_recipients(RecordingEmailSender())
    assert sender is not None

    with caplog.at_level(logging.INFO):
        sender.send(_message("e2e-run-1@e2e.invalid"))
        _report_sent("skipped")
        sender.send(_message("driver@example.com"))
        _report_sent("real")

    assert _reported(caplog) == ["real"]


def test_a_skip_drops_at_most_one_event(caplog: pytest.LogCaptureFixture) -> None:
    """The mark is used up by the record it drops, so a later event is always kept."""
    sender = skip_reserved_recipients(RecordingEmailSender())
    assert sender is not None

    with caplog.at_level(logging.INFO):
        sender.send(_message("e2e-run-1@e2e.invalid"))
        _report_sent("skipped")
        _report_sent("later")

    assert _reported(caplog) == ["later"]


def test_a_concurrent_request_keeps_its_event(caplog: pytest.LogCaptureFixture) -> None:
    """A real send reported while another context's skip is unreported is still logged."""
    sender = skip_reserved_recipients(RecordingEmailSender())
    assert sender is not None

    with caplog.at_level(logging.INFO), ThreadPoolExecutor(max_workers=1) as other_request:
        sender.send(_message("e2e-run-1@e2e.invalid"))
        other_request.submit(_report_sent, "real").result()
        _report_sent("skipped")

    assert _reported(caplog) == ["real"]


def test_skipping_another_kind_of_mail_drops_no_event(caplog: pytest.LogCaptureFixture) -> None:
    """Only a verification email's skip has an event to drop."""
    sender = skip_reserved_recipients(RecordingEmailSender())
    assert sender is not None

    with caplog.at_level(logging.INFO):
        sender.send(_message("e2e-run-1@e2e.invalid", purpose="reset_password"))
        _report_sent("real")

    assert _reported(caplog) == ["real"]
