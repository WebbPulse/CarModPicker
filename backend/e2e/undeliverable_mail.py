"""The only place this suite makes an address for a request that sends mail.

Ephemeral users live on `e2e.invalid`, which no mail server answers, so a stage whose SES
accepts the send turns each one into a hard bounce against the account's reputation. The
ephemeral delete route takes no other domain, so the address cannot be swapped for the SES
mailbox simulator without leaking the user. The address is therefore refused outright
everywhere but the stages known never to hand the message to a mail server.
"""

from __future__ import annotations

from typing import Final

from webbpulse.e2e.ephemeral import ephemeral_email

STAGES_THAT_NEVER_DELIVER: Final = frozenset({"local", "staging"})
"""The local stack configures no sender, and staging's SES is sandboxed, so it refuses the recipient.

Remove `staging` before its SES account is given production access.
"""


class UndeliverableRecipientError(RuntimeError):
    """A test asked for an undeliverable address on a stage that would really mail it."""


def mailed_ephemeral_email(environment: str, run_id: str) -> str:
    """An ephemeral address for a request that makes the product send mail.

    Args:
        environment: The stage the suite runs against, `E2EEnvironment.environment`.
        run_id: The id the address carries, so a leaked user is traceable to its run.

    Returns:
        An `e2e-<run_id>@e2e.invalid` address.

    Raises:
        UndeliverableRecipientError: The stage is production, or any other stage not known
            to refuse the message before it leaves.
    """
    if environment.strip().lower() not in STAGES_THAT_NEVER_DELIVER:
        msg = (
            f"Refusing to mail an undeliverable address from {environment or 'an unnamed stage'!r}: "
            "SES would accept it and record a hard bounce."
        )
        raise UndeliverableRecipientError(msg)
    return ephemeral_email(run_id)
