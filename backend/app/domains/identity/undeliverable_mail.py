"""Keeps identity mail for undeliverable `.invalid` addresses away from SES.

A temporary, product-side skip that PLAT-972 replaces in the shared mailer. The deployed
e2e suite registers a user at an `e2e-<run>@e2e.invalid` address, the only kind the
ephemeral delete route accepts. RFC 2606 reserves `.invalid`, so nobody can own such an
address and no mail to it can arrive. A sandboxed SES account refuses the send, which
registration would report as `EMAIL_UNAVAILABLE`, and an account with production access
would record a hard bounce.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from typing import TYPE_CHECKING, Final

from webbpulse.identity.email import EmailSender

if TYPE_CHECKING:  # pragma: no cover
    from webbpulse.identity.email import EmailMessage

logger = logging.getLogger(__name__)

RESERVED_TLD: Final = "invalid"
"""The top level domain RFC 2606 guarantees never resolves."""

SKIPPED_EVENT: Final = "email.skipped_reserved_recipient"
"""The event a skipped send logs, distinct from every event that says mail was sent."""

SKIPPED_MESSAGE_ID: Final = "skipped-reserved-recipient"
"""The message id answered for a send that was skipped."""

LINK_LOGGER: Final = "webbpulse.identity.verification"
"""The package logger that records a link as mailed once the sender returns."""

LINK_MAILED_EVENTS: Final = frozenset({"email.verification_sent", "password.reset_requested", "email.change_requested"})
"""The events `LINK_LOGGER` writes for a mailed link, which a skipped send must not produce."""

_last_send_skipped: ContextVar[bool] = ContextVar("identity_last_send_skipped", default=False)


def is_reserved_recipient(address: str) -> bool:
    """Whether an address is on the reserved `.invalid` top level domain.

    Args:
        address: The recipient address.

    Returns:
        True only when the last label of the address's domain is `invalid`, in any case.
    """
    _, at, domain = address.strip().rpartition("@")
    return bool(at) and domain.rpartition(".")[2].lower() == RESERVED_TLD


class SkippedLinkFilter(logging.Filter):
    """Drops the package's "link mailed" events when the send before them was skipped."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Decide whether a record is logged.

        Args:
            record: The record `LINK_LOGGER` is about to handle.

        Returns:
            False for a mailed event that follows a skipped send in the same request.
        """
        return not (_last_send_skipped.get() and getattr(record, "event", None) in LINK_MAILED_EVENTS)


_SKIPPED_LINK_FILTER: Final = SkippedLinkFilter()


class ReservedRecipientSkippingSender(EmailSender):
    """An `EmailSender` that accepts mail to a reserved address without sending it."""

    def __init__(self, sender: EmailSender) -> None:
        """Wrap the sender every other recipient goes through.

        Args:
            sender: The sender that hands mail to SES.
        """
        self._sender = sender

    def send(self, message: EmailMessage) -> str:
        """Send one message, unless its recipient is on a reserved domain.

        Args:
            message: The rendered message.

        Returns:
            The provider's message id, or `SKIPPED_MESSAGE_ID` when nothing was sent.

        Raises:
            webbpulse.identity.email.EmailSendFailed: When the provider refuses the send.
        """
        skipped = is_reserved_recipient(message.to)
        _last_send_skipped.set(skipped)
        if skipped:
            logger.info("Skipped identity mail to a reserved address.", extra={"event": SKIPPED_EVENT})
            return SKIPPED_MESSAGE_ID
        return self._sender.send(message)


def skip_reserved_recipients(sender: EmailSender | None) -> EmailSender | None:
    """Wrap a sender so reserved addresses are never mailed or logged as mailed.

    Args:
        sender: The composed sender, or `None` where the environment sends no mail.

    Returns:
        The wrapped sender, or `None` when there was none, so the router still declares
        no email route there.
    """
    if sender is None:
        return None
    logging.getLogger(LINK_LOGGER).addFilter(_SKIPPED_LINK_FILTER)
    return ReservedRecipientSkippingSender(sender)
