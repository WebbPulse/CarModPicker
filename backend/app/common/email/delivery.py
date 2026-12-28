"""The CarModPicker brand and the process-wide capped sender.

Sending goes through `webbpulse.identity.email.deliver(email_sender(), message, event=...)`,
which answers whether the message went rather than raising, because no email this product
sends is the thing the caller is doing: a price alert is already evaluated by the time its
message is rendered, and a `False` leaves the alert unstamped so the next observation
retries. The sender itself is composed by the library's `build_email_sender`, so SES, the
cap and their order are the same in every product.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Final

from webbpulse.email_cap import EmailCapLimits, EmailCapPolicy, EmailSendCap
from webbpulse.email_layout import EmailBlock, EmailBrand, EmailLink, Paragraph
from webbpulse.identity.email import EmailMessage, EmailSender, build_email_sender, render_branded

from app.common.core.config import settings

if TYPE_CHECKING:
    from collections.abc import Sequence

CONFIGURATION_SET: Final = "carmodpicker-transactional"
"""The SES configuration set `terraform/ses.tf` creates, which every send names."""

EMAIL_CAP_POLICY: Final = EmailCapPolicy(
    standard=EmailCapLimits(per_recipient=10, daily=500),
)
"""Send caps for product mail: ten a day to one address, five hundred a day in all.

Identity mail is sent by the identity function's own sender and is not counted here.
"""


@dataclass(frozen=True, slots=True)
class ProductEmailSettings:
    """The two fields `webbpulse.identity.email.EmailSenderSettings` reads, for product mail.

    Attributes:
        email_from: The verified SES identity product mail is sent from; empty sends none.
        ses_configuration_set: The SES configuration set every send names.
    """

    email_from: str
    ses_configuration_set: str | None = CONFIGURATION_SET


@dataclass(slots=True)
class _InjectedSender:
    """The sender `reset_email_sender` injected, which wins over the configured one.

    Attributes:
        sender: The injected sender, or `None` to use the one built from settings.
    """

    sender: EmailSender | None = None


_injected: Final = _InjectedSender()


def _region_name() -> str | None:
    """The configured region, or `None` when unset or "auto" so boto3 resolves it.

    Returns:
        The region name, or `None`.
    """
    region = settings.AWS_REGION
    if not region or region == "auto":
        return None
    return region


def email_brand() -> EmailBrand:
    """The CarModPicker brand every product email renders with.

    The default accent and theme match the identity emails, which render from the same
    package defaults, so a price alert and a verification email look like one product.

    Returns:
        The brand, with links on this environment's own frontend.
    """
    base = settings.frontend_base_url
    return EmailBrand(
        product_name=settings.PROJECT_NAME,
        home_url=base,
        footer_links=(EmailLink("Privacy", f"{base}/privacy-policy"),),
    )


def render(
    *,
    to: str,
    subject: str,
    blocks: Sequence[EmailBlock],
    tags: dict[str, str],
    preheader: str = "",
    footer_note: str = "",
    footer_links: Sequence[EmailLink] = (),
    headers: dict[str, str] | None = None,
    reply_to: Sequence[str] = (),
) -> EmailMessage:
    """Render one CarModPicker message in HTML and plain text through the shared shell.

    Args:
        to: The recipient address.
        subject: The subject line.
        blocks: The body, as `webbpulse.email_layout` blocks.
        tags: SES message tags; `purpose` names the message for logs and the cap.
        preheader: The inbox preview line.
        footer_note: A muted paragraph above the footer links, omitted when empty.
        footer_links: Links added to the brand's own footer links.
        headers: Extra message headers, such as `List-Unsubscribe`.
        reply_to: The addresses a reply goes to; empty for mail nobody should answer.

    Returns:
        The rendered message, ready for any `EmailSender`.
    """
    return render_branded(
        email_brand(),
        to=to,
        subject=subject,
        blocks=blocks,
        preheader=preheader,
        footer_note=Paragraph(footer_note) if footer_note else None,
        footer_links=footer_links,
        tags=tags,
        headers=headers,
        reply_to=reply_to,
    )


def sender_settings() -> ProductEmailSettings:
    """The sender settings for product mail, read from `EMAIL_FROM`.

    Returns:
        The from address and the transactional configuration set.
    """
    return ProductEmailSettings(email_from=settings.EMAIL_FROM)


@cache
def _configured_sender() -> EmailSender | None:
    """The sender settings describe, resolved once per process.

    Returns:
        The capped SES sender, or `None` when email is disabled or has no from address.
    """
    if not settings.EMAIL_ENABLED or not settings.EMAIL_FROM:
        return None

    region = _region_name()
    cap = EmailSendCap(
        EMAIL_CAP_POLICY,
        prefix=settings.dynamodb_table_prefix,
        region_name=region,
        endpoint_url=settings.DYNAMODB_ENDPOINT_URL or None,
    )
    return build_email_sender(sender_settings(), cap=cap, region_name=region)


def email_sender() -> EmailSender | None:
    """The process-wide sender, or `None` when this environment sends no mail.

    Built on first use rather than at import, so a function with no SES grant never
    constructs a client. `None` is an ordinary state: local runs and the test suite
    have no SES identity.

    Returns:
        The capped SES sender, or `None` when email is disabled or has no from address.
    """
    if _injected.sender is not None:
        return _injected.sender
    return _configured_sender()


def reset_email_sender(sender: EmailSender | None = None) -> None:
    """Replace the process-wide sender, which is how a test injects a recorder.

    Args:
        sender: The sender to use, or `None` to resolve it from settings on next use.
    """
    _injected.sender = sender
    _configured_sender.cache_clear()
