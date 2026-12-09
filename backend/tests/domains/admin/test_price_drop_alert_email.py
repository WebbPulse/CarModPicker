"""The price drop alert email, rendered and sent through the shared sender."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest
from webbpulse.email_unsubscribe import ONE_CLICK_POST, read_unsubscribe_token
from webbpulse.identity.email import RecordingEmailSender

from app.common.core.config import settings
from app.common.email import reset_email_sender
from app.domains.admin.services.price_drop_alert_email import (
    render_price_drop_alert,
    send_price_drop_alert_email,
)


@dataclass(frozen=True)
class Part:
    """A watched part."""

    id: UUID
    name: str | None


@dataclass(frozen=True)
class Retailer:
    """The retailer whose listing dropped."""

    name: str | None


@dataclass(frozen=True)
class Alert:
    """The alert being fired."""

    id: UUID
    user_id: UUID = field(default_factory=uuid4)


@pytest.fixture(autouse=True)
def _signing_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Sign unsubscribe tokens with a test key, and drop any injected sender afterwards."""
    monkeypatch.setattr(settings, "SECRET_KEY_SETTING", "test-signing-key-not-a-real-one")
    yield
    reset_email_sender()


def _token_from(header: str) -> str:
    """The token in a `List-Unsubscribe` header value."""
    return header.split("token=")[1].rstrip(">")


def test_the_message_names_the_part_price_and_retailer() -> None:
    """Subject, body and links say what dropped, where, and to what."""
    part = Part(id=uuid4(), name="Coilovers")
    message = render_price_drop_alert(
        to="watcher@example.com",
        part=part,
        retailer=Retailer(name="Tire Rack"),
        price_cents=123_456,
        alert=Alert(uuid4()),
    )

    assert message.to == "watcher@example.com"
    assert message.subject == "[CarModPicker] Price drop on Coilovers"
    assert "$1234.56" in message.text
    assert "Tire Rack" in message.text
    assert f"{settings.frontend_base_url}/parts/{part.id}" in message.html
    assert message.tags == {"purpose": "price_drop_alert"}


def test_the_unsubscribe_link_carries_a_shared_token_for_this_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one-click headers and the footer carry one shared token naming the watcher and alert."""
    monkeypatch.setattr(settings, "API_URL", "https://api.staging.carmodpicker.com")
    alert = Alert(uuid4())
    message = render_price_drop_alert(
        to="watcher@example.com", part=Part(uuid4(), "Intake"), retailer=Retailer("Shop"), price_cents=100, alert=alert
    )

    header = message.headers["List-Unsubscribe"]
    assert header.startswith("<https://api.staging.carmodpicker.com/api/part-price-alerts/unsubscribe?token=")
    assert message.headers["List-Unsubscribe-Post"] == ONE_CLICK_POST
    token = _token_from(header)
    assert token in message.html
    grant = read_unsubscribe_token(token, secret=settings.SECRET_KEY)
    assert grant.subject == str(alert.user_id)
    assert grant.list_id == f"price-alert:{alert.id}"


def test_a_plain_http_origin_gets_the_footer_link_but_no_one_click_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """A local HTTP origin cannot carry RFC 8058 headers, so only the footer link is rendered."""
    monkeypatch.setattr(settings, "API_URL", "http://localhost:8000")
    message = render_price_drop_alert(
        to="watcher@example.com",
        part=Part(uuid4(), "Intake"),
        retailer=Retailer("Shop"),
        price_cents=100,
        alert=Alert(uuid4()),
    )

    assert message.headers == {}
    assert "http://localhost:8000/api/part-price-alerts/unsubscribe?token=" in message.html


def test_names_from_user_input_are_escaped() -> None:
    """A part or retailer name is user input and never reaches the HTML raw."""
    message = render_price_drop_alert(
        to="watcher@example.com",
        part=Part(uuid4(), "<script>x</script>"),
        retailer=Retailer('"Bad" & Co'),
        price_cents=100,
        alert=Alert(uuid4()),
    )

    assert "<script>x</script>" not in message.html
    assert "&lt;script&gt;" in message.html


def test_missing_names_fall_back_to_neutral_wording() -> None:
    """A part or retailer with no name still mails a readable message."""
    message = render_price_drop_alert(
        to="watcher@example.com",
        part=Part(uuid4(), None),
        retailer=Retailer(None),
        price_cents=100,
        alert=Alert(uuid4()),
    )

    assert message.subject == "[CarModPicker] Price drop on your watched part"
    assert "Retailer" in message.text


def test_send_delivers_through_the_shared_sender() -> None:
    """The send renders the message and answers whether the sender accepted it."""
    recorder = RecordingEmailSender()
    reset_email_sender(recorder)

    sent = send_price_drop_alert_email(
        "watcher@example.com", Part(uuid4(), "Exhaust"), Retailer("Shop"), 5_000, Alert(uuid4())
    )

    assert sent is True
    last = recorder.last_for("watcher@example.com")
    assert last is not None
    assert last.subject == "[CarModPicker] Price drop on Exhaust"


def test_send_answers_false_when_the_sender_refuses() -> None:
    """A refused send answers False, so the alert is not stamped and the next drop retries."""
    reset_email_sender(RecordingEmailSender(fail=True))

    assert (
        send_price_drop_alert_email(
            "watcher@example.com", Part(uuid4(), "Exhaust"), Retailer("Shop"), 5_000, Alert(uuid4())
        )
        is False
    )
