"""The CarModPicker brand, the process-wide capped sender, and a send that never raises.

`deliver` is the only entry point a caller uses. It answers whether the message went
rather than raising, because no email this product sends is the thing the caller is
doing: a price alert is already evaluated by the time its message is rendered, and a
`False` leaves the alert unstamped so the next observation retries.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Final

from webbpulse.email_cap import EmailCapLimits, EmailCapPolicy, EmailSendCap
from webbpulse.email_layout import EmailBlock, EmailBrand, EmailLink, Paragraph
from webbpulse.identity.email import (
    CappedEmailSender,
    EmailMessage,
    EmailSender,
    EmailSendFailed,
    SesV2Client,
    SesV2EmailSender,
    render_branded,
)

from app.common.core.config import settings

_log = logging.getLogger(__name__)

CONFIGURATION_SET: Final = "carmodpicker-transactional"
"""The SES configuration set `terraform/ses.tf` creates, which every send names."""

EMAIL_CAP_POLICY: Final = EmailCapPolicy(
    standard=EmailCapLimits(per_recipient=10, daily=500),
)
"""Send caps for product mail: ten a day to one address, five hundred a day in all.

Identity mail is sent by the identity function's own sender and is not counted here.
"""

_sender: EmailSender | None = None

_resolved = False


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
    )


def build_email_sender(client: SesV2Client, cap: EmailSendCap) -> CappedEmailSender:
    """Put an SES v2 sender from `EMAIL_FROM` behind a send cap.

    Args:
        client: An SES v2 client.
        cap: The cap every send is counted against.

    Returns:
        The capped sender.

    Raises:
        ValueError: When `EMAIL_FROM` is empty.
    """
    ses = SesV2EmailSender(client, from_address=settings.EMAIL_FROM, configuration_set=CONFIGURATION_SET)
    return CappedEmailSender(ses, cap)


def email_sender() -> EmailSender | None:
    """The process-wide sender, or `None` when this environment sends no mail.

    Built on first use rather than at import, so a function with no SES grant never
    constructs a client. `None` is an ordinary state: local runs and the test suite
    have no SES identity.

    Returns:
        The capped SES sender, or `None` when email is disabled or has no from address.
    """
    global _sender, _resolved
    if _resolved:
        return _sender

    _resolved = True
    if not settings.EMAIL_ENABLED or not settings.EMAIL_FROM:
        _sender = None
        return None

    import boto3

    region = _region_name()
    cap = EmailSendCap(
        EMAIL_CAP_POLICY,
        prefix=settings.dynamodb_table_prefix,
        region_name=region,
        endpoint_url=settings.DYNAMODB_ENDPOINT_URL or None,
    )
    _sender = build_email_sender(boto3.client("sesv2", region_name=region), cap)
    return _sender


def reset_email_sender(sender: EmailSender | None = None) -> None:
    """Replace the process-wide sender, which is how a test injects a recorder.

    Args:
        sender: The sender to use, or `None` to resolve it from settings on next use.
    """
    global _sender, _resolved
    _sender = sender
    _resolved = sender is not None


def deliver(message: EmailMessage, *, event: str) -> bool:
    """Send one message, answering whether it went, and never raising.

    No sender configured, a capped send and a provider refusal all answer `False`,
    and are logged with the event rather than the recipient's address.

    Args:
        message: The rendered message.
        event: A short name for the send, used only in log lines.

    Returns:
        True when the provider accepted the message.
    """
    sender = email_sender()
    if sender is None:
        _log.debug("Email disabled, skipping a send.", extra={"event": event})
        return False

    try:
        message_id = sender.send(message)
    except EmailSendFailed as exc:
        _log.info(
            "An email was not delivered.",
            extra={"event": event, "reason": "send_failed", "error": type(exc.__cause__ or exc).__name__},
        )
        return False

    if not message_id:
        _log.info("An email was not delivered.", extra={"event": event, "reason": "capped"})
        return False
    return True
