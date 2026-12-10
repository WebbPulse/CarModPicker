"""The price drop alert email: what a watcher gets when a part falls under their threshold.

The unsubscribe link carries a 30 day HS256 token signed with `SECRET_KEY`, because the
reader is by construction not signed in and no identity access token can stand in for
it. `GET /api/part-price-alerts/unsubscribe` is what reads it.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final, Protocol
from urllib.parse import quote
from uuid import UUID

from webbpulse.email_layout import Button, EmailLink, Heading, Paragraph, Strong
from webbpulse.identity.email import EmailMessage, deliver

from app.common.core.config import settings
from app.common.email import email_sender, render

SUBJECT_PREFIX: Final = "[CarModPicker] Price drop on"

UNSUBSCRIBE_TOKEN_LIFETIME: Final = timedelta(days=30)

UNSUBSCRIBE_PURPOSE: Final = "price_alert_unsubscribe"

DEFAULT_PART_NAME: Final = "your watched part"

DEFAULT_RETAILER_NAME: Final = "Retailer"


class AlertedPart(Protocol):
    """The part an alert watches, as far as its email needs it."""

    @property
    def id(self) -> UUID | str:
        """The part's id, which its page URL is built from."""
        ...

    @property
    def name(self) -> str | None:
        """The part's display name."""
        ...


class AlertedRetailer(Protocol):
    """The retailer whose listing dropped."""

    @property
    def name(self) -> str | None:
        """The retailer's display name."""
        ...


class PriceAlert(Protocol):
    """The alert being fired."""

    @property
    def id(self) -> UUID | str:
        """The alert's id, which the unsubscribe token names."""
        ...


def unsubscribe_url(alert_id: UUID | str) -> str:
    """The one-click unsubscribe link for one alert, signed for 30 days.

    Args:
        alert_id: The alert the link deactivates.

    Returns:
        An absolute API URL carrying the signed token.
    """
    from app.common.api.dependencies.auth import create_access_token

    token = create_access_token(
        data={"sub": str(alert_id), "purpose": UNSUBSCRIBE_PURPOSE},
        expires_delta=UNSUBSCRIBE_TOKEN_LIFETIME,
    )
    return f"{settings.api_base_url}/api/part-price-alerts/unsubscribe?token={quote(token, safe='')}"


def render_price_drop_alert(
    *,
    to: str,
    part: AlertedPart,
    retailer: AlertedRetailer,
    price_cents: int,
    alert: PriceAlert,
) -> EmailMessage:
    """Render the price drop alert for one watcher.

    Args:
        to: The watcher's address.
        part: The part whose price dropped.
        retailer: The retailer whose listing dropped.
        price_cents: The new price, in cents.
        alert: The alert being fired.

    Returns:
        The rendered message, with a `List-Unsubscribe` header and footer link.
    """
    part_name = part.name or DEFAULT_PART_NAME
    retailer_name = retailer.name or DEFAULT_RETAILER_NAME
    price = f"${price_cents / 100:.2f}"
    part_url = f"{settings.frontend_base_url}/parts/{quote(str(part.id), safe='')}"
    unsubscribe = unsubscribe_url(alert.id)
    return render(
        to=to,
        subject=f"{SUBJECT_PREFIX} {part_name}",
        preheader=f"{part_name} is now {price} at {retailer_name}.",
        blocks=[
            Heading(f"Price drop on {part_name}"),
            Paragraph("A part you're tracking just dropped to ", Strong(price), f" at {retailer_name}."),
            Button("View part", part_url, show_url=True),
        ],
        footer_note="You are getting this because you set a price alert on this part.",
        footer_links=(EmailLink("Unsubscribe from this alert", unsubscribe),),
        tags={"purpose": "price_drop_alert"},
        headers={"List-Unsubscribe": f"<{unsubscribe}>"},
    )


def send_price_drop_alert_email(
    to_email: str,
    part: AlertedPart,
    retailer: AlertedRetailer,
    price_cents: int,
    alert: PriceAlert,
) -> bool:
    """Render and send the price drop alert, answering whether it went.

    A `False` leaves `last_fired_at` alone, so the next observation retries.

    Args:
        to_email: The watcher's address.
        part: The part whose price dropped.
        retailer: The retailer whose listing dropped.
        price_cents: The new price, in cents.
        alert: The alert being fired.

    Returns:
        True when the provider accepted the message.
    """
    message = render_price_drop_alert(to=to_email, part=part, retailer=retailer, price_cents=price_cents, alert=alert)
    return deliver(email_sender(), message, event="price_drop_alert")
