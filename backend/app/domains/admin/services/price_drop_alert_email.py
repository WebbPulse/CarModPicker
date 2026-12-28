"""The price drop alert email: what a watcher gets when a part falls under their threshold.

The unsubscribe link carries a 30 day `webbpulse.email_unsubscribe` token signed with
`SECRET_KEY`, because the reader is by construction not signed in and no identity access
token can stand in for it. `GET /api/part-price-alerts/unsubscribe` hands it from the
footer link to the frontend's confirm page and changes nothing, and `POST` on the same URL
is the RFC 8058 one-click a mail client sends from the `List-Unsubscribe` header.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol
from urllib.parse import quote, urlsplit

from webbpulse.email_layout import Button, EmailLink, Heading, Paragraph, Strong
from webbpulse.email_unsubscribe import list_unsubscribe_headers
from webbpulse.identity.email import EmailMessage, deliver

from app.common.core.config import settings
from app.common.email import email_sender, render
from app.domains.admin.services.price_alert_unsubscribe import mint_alert_unsubscribe_token

if TYPE_CHECKING:
    from uuid import UUID

SUBJECT_PREFIX: Final = "[CarModPicker] Price drop on"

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
        """The alert's id, which the unsubscribe token's list id names."""
        ...

    @property
    def user_id(self) -> UUID | str:
        """The watcher's user id, which the unsubscribe token names as its subject."""
        ...


def unsubscribe_url(alert: PriceAlert) -> str:
    """The one-click unsubscribe link for one alert, signed for 30 days.

    Args:
        alert: The alert the link deactivates.

    Returns:
        An absolute API URL carrying the signed token.
    """
    token = mint_alert_unsubscribe_token(alert)
    return f"{settings.api_base_url}/api/part-price-alerts/unsubscribe?token={quote(token, safe='')}"


def unsubscribe_headers(url: str) -> dict[str, str]:
    """The RFC 8058 one-click headers for an unsubscribe link, or none off HTTPS.

    A local run's API origin is plain HTTP, which RFC 8058 does not allow in the header, and
    a local run sends no mail; every deployed origin is HTTPS.

    Args:
        url: The absolute unsubscribe URL.

    Returns:
        `List-Unsubscribe` and `List-Unsubscribe-Post`, or an empty mapping for a non-HTTPS URL.
    """
    if urlsplit(url).scheme != "https":
        return {}
    return list_unsubscribe_headers(url)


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
        The rendered message, with one-click unsubscribe headers and a footer link.
    """
    part_name = part.name or DEFAULT_PART_NAME
    retailer_name = retailer.name or DEFAULT_RETAILER_NAME
    price = f"${price_cents / 100:.2f}"
    part_url = f"{settings.frontend_base_url}/parts/{quote(str(part.id), safe='')}"
    unsubscribe = unsubscribe_url(alert)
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
        headers=unsubscribe_headers(unsubscribe),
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
