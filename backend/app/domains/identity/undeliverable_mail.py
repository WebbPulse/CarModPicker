"""Keeps identity mail for the e2e suite's own users away from SES.

The deployed suite registers a user at an `e2e-<run>@e2e.invalid` address, the only kind
the ephemeral delete route accepts. RFC 2606 reserves the domain, so nobody can own such
an address and no mail to it can arrive. A sandboxed SES account refuses the send, which
registration would report as `EMAIL_UNAVAILABLE`, and an account with production access
would record a hard bounce. PLAT-972 moves this into the shared mailer.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from webbpulse.identity.email import EmailSender
from webbpulse.identity.ephemeral_sweep import is_ephemeral_email

if TYPE_CHECKING:  # pragma: no cover
    from webbpulse.identity.email import EmailMessage

logger = logging.getLogger(__name__)

SKIPPED_MESSAGE_ID: Final = "skipped-ephemeral-recipient"
"""The message id answered for a send that was skipped, for the log line only."""


class EphemeralSkippingSender(EmailSender):
    """An `EmailSender` that reports mail to an ephemeral e2e user as sent, without sending it."""

    def __init__(self, sender: EmailSender) -> None:
        """Wrap the sender every other recipient goes through.

        Args:
            sender: The sender that hands mail to SES.
        """
        self._sender = sender

    def send(self, message: EmailMessage) -> str:
        """Send one message, unless its recipient is an ephemeral e2e user.

        Args:
            message: The rendered message.

        Returns:
            The provider's message id, or `SKIPPED_MESSAGE_ID` when nothing was sent.

        Raises:
            webbpulse.identity.email.EmailSendFailed: When the provider refuses the send.
        """
        if is_ephemeral_email(message.to):
            logger.info(
                "Skipped identity mail to an ephemeral e2e user.",
                extra={"event": "email.ephemeral_skipped"},
            )
            return SKIPPED_MESSAGE_ID
        return self._sender.send(message)


def skip_ephemeral_recipients(sender: EmailSender | None) -> EmailSender | None:
    """Wrap a sender so ephemeral e2e users are never mailed.

    Args:
        sender: The composed sender, or `None` where the environment sends no mail.

    Returns:
        The wrapped sender, or `None` when there was none, so the router still declares
        no email route there.
    """
    return None if sender is None else EphemeralSkippingSender(sender)
