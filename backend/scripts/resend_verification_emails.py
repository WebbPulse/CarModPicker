"""Mail a fresh verification link to password accounts that never received one.

Written for CAR-184: while SES was in the sandbox, sign-up created the account but the
verification email was refused, so those people cannot sign in. The link comes from the
identity package's own `LinkService`, bound to the address it is mailed to, and the
existing `/verify-email` page spends it. This script never writes `email_verified`:
only a clicked link does.

Dry run by default: it prints counts and sends nothing until `--send`. It prints counts
only, never an address, a user id or a link. `--send` also needs `--expect N`, the
pending count the dry run printed, so a wrong window or environment is refused.

Idempotent: before each send the user's row is claimed by a conditional write of
`verification_resent_at`, which a re-run skips. The claim is released only when SES
definitely refused the message. A send whose outcome is unknown, such as a timeout, stays
claimed and is counted as unconfirmed, because a missed email is better than two.

The stop signal is the SES account suppression list, which SES adds an address to on a
hard bounce or a complaint. It is compared with every address this script has ever
mailed, so other mail does not count and a stopped campaign stays stopped on a re-run.
The check runs before the first send, after each batch once feedback has had time to
arrive, and after the last batch. An unreadable list stops the run.

Profiles: a dry run only reads, so run it as `CarModPicker-<Env>/AgentToolkit`. `--send`
writes to DynamoDB and sends mail, so it needs `CarModPicker-<Env>/AdministratorAccess`.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from botocore.exceptions import BotoCoreError, ClientError
from webbpulse.email_layout import Button, EmailLink, Paragraph
from webbpulse.identity.email import EmailSendFailed, email_brand, render_branded
from webbpulse.identity.flows import PASSWORD_CREDENTIAL_TYPE
from webbpulse.identity.verification import describe_expiry

from app.common.db.dynamo.serialization import UNIQUE_KEY_PREFIX, encode_datetime
from app.common.db.dynamo.tables import USERS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable, Mapping, Sequence

    from mypy_boto3_sesv2 import SESV2Client
    from webbpulse.dynamodb import Repository
    from webbpulse.identity import IdentitySettings
    from webbpulse.identity.email import EmailMessage, EmailSender
    from webbpulse.identity.storage import CredentialStore
    from webbpulse.identity.verification import LinkService

LEDGER_FIELD: Final = "verification_resent_at"
DEFAULT_REGION: Final = "us-west-2"

MAX_PER_MINUTE: Final = 60
MAX_BATCH_SIZE: Final = 25
MIN_SETTLE_SECONDS: Final = 60
MAX_BOUNCE_RATE: Final = 0.05
MAX_COMPLAINT_RATE: Final = 0.001
RATE_FLOOR: Final = 20
"""The smallest denominator a rate is computed over, so one early bounce is not 100%."""

MAX_CONSECUTIVE_FAILURES: Final = 3
SERVER_ERROR: Final = 500

REQUIRED_REASONS: Final = frozenset({"BOUNCE", "COMPLAINT"})

SendResult = Literal["sent", "skipped", "refused", "unconfirmed"]


@dataclass(frozen=True, slots=True)
class Window:
    """A half-open range of account creation times.

    Attributes:
        start: The first instant included.
        end: The first instant excluded.
    """

    start: datetime
    end: datetime

    @classmethod
    def from_dates(cls, first: date, last: date) -> Window:
        """The window covering two UTC dates and every day between them.

        Args:
            first: The first day included.
            last: The last day included.

        Returns:
            The window.

        Raises:
            ValueError: When `last` is before `first`.
        """
        if last < first:
            msg = "The window ends before it starts."
            raise ValueError(msg)
        start = datetime(first.year, first.month, first.day, tzinfo=UTC)
        end = datetime(last.year, last.month, last.day, tzinfo=UTC) + timedelta(days=1)
        return cls(start=start, end=end)

    def contains(self, created_at: object) -> bool:
        """Whether a stored creation time falls in the window.

        Args:
            created_at: The row's `created_at`, normally an ISO 8601 string.

        Returns:
            True when it parses and is inside; a missing or malformed value is outside.
        """
        if not isinstance(created_at, str):
            return False
        try:
            moment = datetime.fromisoformat(created_at)
        except ValueError:
            return False
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return self.start <= moment < self.end


@dataclass(frozen=True, slots=True)
class Candidate:
    """One user to mail.

    Attributes:
        user_id: The users row's id.
        email: The address as stored on the row.
    """

    user_id: str
    email: str = field(repr=False)


@dataclass(slots=True)
class Selection:
    """Who a run would mail, and the counts that explain it.

    Attributes:
        pending: The users to mail, in id order.
        mailed: Every address this script has mailed before, in any window.
        scanned: How many user rows the table holds.
        unverified: How many enabled, unverified accounts the window holds.
        without_password: How many of those have no password credential.
        already_sent: How many of those an earlier run mailed.
        suppressed: How many of those SES would refuse to deliver to.
    """

    pending: list[Candidate] = field(default_factory=list)
    mailed: set[str] = field(default_factory=set)
    scanned: int = 0
    unverified: int = 0
    without_password: int = 0
    already_sent: int = 0
    suppressed: int = 0


@dataclass(frozen=True, slots=True)
class Limits:
    """How fast a run sends and when it stops.

    Attributes:
        per_minute: The most sends started in a minute.
        batch_size: How many sends go out between two feedback checks.
        settle_seconds: How long to wait for bounces before each check.
        bounce_rate: The highest tolerated share of mailed addresses that bounced.
        complaint_rate: The highest tolerated share that complained.
    """

    per_minute: int = 10
    batch_size: int = 10
    settle_seconds: int = 120
    bounce_rate: float = MAX_BOUNCE_RATE
    complaint_rate: float = MAX_COMPLAINT_RATE

    def __post_init__(self) -> None:
        """Refuse limits looser than the caps.

        Raises:
            ValueError: When a limit is outside its allowed range.
        """
        if not 1 <= self.per_minute <= MAX_PER_MINUTE:
            msg = f"The send rate must be 1 to {MAX_PER_MINUTE} a minute."
            raise ValueError(msg)
        if not 1 <= self.batch_size <= MAX_BATCH_SIZE:
            msg = f"The batch size must be 1 to {MAX_BATCH_SIZE}."
            raise ValueError(msg)
        if self.settle_seconds < MIN_SETTLE_SECONDS:
            msg = f"The settle time must be at least {MIN_SETTLE_SECONDS} seconds."
            raise ValueError(msg)
        if not 0 <= self.bounce_rate <= MAX_BOUNCE_RATE:
            msg = f"The bounce rate must be 0 to {MAX_BOUNCE_RATE}."
            raise ValueError(msg)
        if not 0 <= self.complaint_rate <= MAX_COMPLAINT_RATE:
            msg = f"The complaint rate must be 0 to {MAX_COMPLAINT_RATE}."
            raise ValueError(msg)

    @property
    def interval(self) -> float:
        """The seconds between two sends."""
        return 60 / self.per_minute


@dataclass(slots=True)
class Outcome:
    """What a sending run did. Holds no identifier of any user.

    Attributes:
        sent: Messages SES accepted.
        skipped: Users who verified, changed or were claimed since the selection.
        refused: Messages SES refused; a re-run tries them again.
        unconfirmed: Sends with an unknown outcome; a re-run skips them.
        stopped: Why the run ended early or must not be resumed, or empty.
        error_codes: Provider error codes and how often each occurred.
    """

    sent: int = 0
    skipped: int = 0
    refused: int = 0
    unconfirmed: int = 0
    stopped: str = ""
    error_codes: dict[str, int] = field(default_factory=dict)


class SuppressionFeedback:
    """Bounces and complaints, read from the SES account suppression list."""

    def __init__(self, client: SESV2Client) -> None:
        """Bind to an SES v2 client.

        Args:
            client: The client for the account mail is sent from.
        """
        self._client = client

    def problem(self) -> str:
        """Why this account cannot send safely, or empty when it can.

        Returns:
            A sentence when SES is unhealthy, or does not suppress both bounces and
            complaints and so would leave the stop signal blind.
        """
        account = self._client.get_account()
        if not account.get("SendingEnabled") or account.get("EnforcementStatus") != "HEALTHY":
            return "SES sending is paused or under review"
        reasons = set(account.get("SuppressionAttributes", {}).get("SuppressedReasons", []))
        if not reasons >= REQUIRED_REASONS:
            return "the SES suppression list does not record both bounces and complaints"
        return ""

    def suppressed(self) -> dict[str, str]:
        """Every suppressed address and why.

        Returns:
            `BOUNCE` or `COMPLAINT` by lowercased address.
        """
        found: dict[str, str] = {}
        response = self._client.list_suppressed_destinations(PageSize=1000)
        while True:
            for entry in response["SuppressedDestinationSummaries"]:
                found[entry["EmailAddress"].lower()] = entry["Reason"]
            token = response.get("NextToken")
            if not token:
                return found
            response = self._client.list_suppressed_destinations(PageSize=1000, NextToken=token)


def select(users: Repository, credentials: CredentialStore, window: Window, suppressed: Mapping[str, str]) -> Selection:
    """Find the unverified password accounts created in a window.

    Args:
        users: The users table.
        credentials: The identity `credentials` store.
        window: The creation times to include.
        suppressed: The addresses SES will not deliver to, lowercased.

    Returns:
        The users to mail and the counts behind the choice.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415

    selection = Selection()
    rows = users.iter_scan(
        filter_expression=~Attr(USERS.partition_key.name).begins_with(UNIQUE_KEY_PREFIX), consistent=True
    )
    for row in rows:
        selection.scanned += 1
        email = str(row.get("email") or "")
        resent = bool(row.get(LEDGER_FIELD))
        if resent and email:
            selection.mailed.add(email.lower())
        if not email or not _is_locked_out(row) or not window.contains(row.get("created_at")):
            continue
        selection.unverified += 1
        user_id = str(row[USERS.partition_key.name])
        if credentials.get(user_id, PASSWORD_CREDENTIAL_TYPE) is None:
            selection.without_password += 1
        elif resent:
            selection.already_sent += 1
        elif email.lower() in suppressed:
            selection.suppressed += 1
        else:
            selection.pending.append(Candidate(user_id=user_id, email=email))
    selection.pending.sort(key=lambda candidate: candidate.user_id)
    return selection


def _is_locked_out(row: Mapping[str, Any]) -> bool:
    """Whether verification is the only thing keeping this account out.

    Args:
        row: The users row.

    Returns:
        True for an unverified account that is not disabled, deleted or a service account.
    """
    return not any(row.get(name) for name in ("email_verified", "disabled", "deleted", "is_service_account"))


def claim(users: Repository, candidate: Candidate, *, now: datetime) -> bool:
    """Record the send on the user's row, only if it is still owed.

    Args:
        users: The users table.
        candidate: The user about to be mailed.
        now: The time to record.

    Returns:
        False when the user verified, was disabled or deleted, changed address or was
        already mailed since the selection.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415
    from webbpulse.dynamodb import ConditionFailed  # noqa: PLC0415

    condition = (
        Attr(LEDGER_FIELD).not_exists()
        & Attr("email").eq(candidate.email)
        & Attr("email_verified").ne(True)  # noqa: FBT003
        & Attr("disabled").ne(True)  # noqa: FBT003
        & Attr("deleted").ne(True)  # noqa: FBT003
    )
    try:
        users.update(
            {USERS.partition_key.name: candidate.user_id},
            update_expression="SET #ledger = :now",
            expression_names={"#ledger": LEDGER_FIELD},
            expression_values={":now": encode_datetime(now)},
            condition=condition,
        )
    except ConditionFailed:
        return False
    return True


def release(users: Repository, candidate: Candidate) -> None:
    """Remove a claim whose message was certainly not sent, so a re-run retries it.

    Args:
        users: The users table.
        candidate: The user whose claim to remove.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415
    from webbpulse.dynamodb import ConditionFailed  # noqa: PLC0415

    try:
        users.update(
            {USERS.partition_key.name: candidate.user_id},
            update_expression="REMOVE #ledger",
            expression_names={"#ledger": LEDGER_FIELD},
            condition=Attr(LEDGER_FIELD).exists(),
        )
    except ConditionFailed:
        return


def render(settings: IdentitySettings, *, to: str, link: str, expiry: str) -> EmailMessage:
    """Render the one email this script sends.

    An expired link is answered by the password reset page, because the page that mails
    another verification link needs a session these users cannot have, and a completed
    reset proves the address too.

    Args:
        settings: The identity settings naming the product and its frontend.
        to: The recipient.
        link: The verification link.
        expiry: The link's lifetime as a phrase.

    Returns:
        The rendered message.
    """
    product = settings.product_name
    reset_page = f"{settings.frontend_base_url}/forgot-password"
    return render_branded(
        email_brand(settings),
        to=to,
        subject=f"Finish setting up your {product} account",
        preheader="Our first confirmation email never reached you. Here is a new link.",
        blocks=[
            Paragraph(
                f"Someone signed up for {product} with this address, but a problem on our side stopped the"
                " confirmation email from being sent. We're sorry about that."
            ),
            Paragraph("If it was you, confirm your address and you can sign in:"),
            Button("Confirm your email address", link, show_url=True),
            Paragraph(
                f"The link works once and expires in {expiry}. After that, ",
                EmailLink("reset your password", reset_page),
                " to get in.",
            ),
            Paragraph("If this was not you, ignore this message and the account stays inactive.", muted=True),
        ],
        tags={"purpose": "verify_email_resend"},
    )


def error_code(error: BaseException) -> str:
    """The provider's code for a failure, never its message, which can quote an address.

    Args:
        error: The failure, or an `EmailSendFailed` wrapping it.

    Returns:
        The AWS error code, or the exception's type name.
    """
    cause = error.__cause__ if isinstance(error, EmailSendFailed) and error.__cause__ is not None else error
    if isinstance(cause, ClientError):
        return cause.response.get("Error", {}).get("Code") or type(cause).__name__
    return type(cause).__name__


def definitely_refused(error: EmailSendFailed) -> bool:
    """Whether SES answered that it did not take the message.

    Args:
        error: The send failure.

    Returns:
        True for a 4xx answer from SES. A server error, a timeout or a dropped connection
        is False, since the message may have gone.
    """
    cause = error.__cause__
    if not isinstance(cause, ClientError):
        return False
    status = cause.response.get("ResponseMetadata", {}).get("HTTPStatusCode", SERVER_ERROR)
    return status < SERVER_ERROR


@dataclass(slots=True)
class Campaign:
    """One sending run over a selection.

    Attributes:
        users: The users table, which also holds the ledger.
        links: The identity package's link service.
        settings: The identity settings the email renders with.
        sender: The sender for the account's SES identity.
        feedback: The bounce and complaint reader.
        limits: The send rate and the stop thresholds.
        sleep: Waits a number of seconds.
        clock: The current time, for the ledger.
        outcome: The run's counts so far.
    """

    users: Repository
    links: LinkService
    settings: IdentitySettings
    sender: EmailSender
    feedback: SuppressionFeedback
    limits: Limits
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    outcome: Outcome = field(default_factory=Outcome)

    def run(self, pending: Sequence[Candidate], mailed: set[str]) -> Outcome:
        """Mail each pending user, pausing for feedback after every batch.

        Args:
            pending: The users to mail.
            mailed: The addresses earlier runs mailed; extended in place.

        Returns:
            The run's counts, with `stopped` set when it ended early.
        """
        if self._must_stop(mailed):
            return self.outcome
        failures = 0
        for index, candidate in enumerate(pending):
            if index and index % self.limits.batch_size == 0:
                self.sleep(max(float(self.limits.settle_seconds), self.limits.interval))
                if self._must_stop(mailed):
                    return self.outcome
            elif index:
                self.sleep(self.limits.interval)
            result = self._mail(candidate)
            if result in {"sent", "unconfirmed"}:
                mailed.add(candidate.email.lower())
            failures = failures + 1 if result in {"refused", "unconfirmed"} else 0
            if failures >= MAX_CONSECUTIVE_FAILURES:
                self.outcome.stopped = f"{failures} sends in a row failed"
                return self.outcome
        if self.outcome.sent or self.outcome.unconfirmed:
            self.sleep(float(self.limits.settle_seconds))
            self._must_stop(mailed)
        return self.outcome

    def _must_stop(self, mailed: set[str]) -> bool:
        """Compare the suppression list with the mailed addresses and record a breach.

        Args:
            mailed: Every address this script has mailed.

        Returns:
            True when a rate is over its threshold or feedback cannot be read.
        """
        try:
            self.outcome.stopped = self.feedback.problem() or self._breach(mailed, self.feedback.suppressed())
        except (ClientError, BotoCoreError) as error:
            self.outcome.stopped = f"SES feedback could not be read ({error_code(error)})"
        return bool(self.outcome.stopped)

    def _breach(self, mailed: set[str], suppressed: Mapping[str, str]) -> str:
        """Which threshold the mailed addresses have crossed, or empty.

        Args:
            mailed: Every address this script has mailed.
            suppressed: The suppression list.

        Returns:
            The breached rate as counts.
        """
        reasons = [suppressed[address] for address in mailed if address in suppressed]
        total = max(len(mailed), RATE_FLOOR)
        bounces, complaints = reasons.count("BOUNCE"), reasons.count("COMPLAINT")
        if bounces / total > self.limits.bounce_rate:
            return f"bounce rate over the threshold: {bounces} of {len(mailed)} mailed"
        if complaints / total > self.limits.complaint_rate:
            return f"complaint rate over the threshold: {complaints} of {len(mailed)} mailed"
        return ""

    def _mail(self, candidate: Candidate) -> SendResult:
        """Claim one user, issue their link and send it, counting the result.

        Args:
            candidate: The user to mail.

        Returns:
            What happened.
        """
        result = self._attempt(candidate)
        setattr(self.outcome, result, getattr(self.outcome, result) + 1)
        return result

    def _attempt(self, candidate: Candidate) -> SendResult:
        """Claim one user, issue their link and send it.

        Args:
            candidate: The user to mail.

        Returns:
            What happened.
        """
        if not claim(self.users, candidate, now=self.clock()):
            return "skipped"
        try:
            issued = self.links.issue(
                candidate.user_id, "verify_email", attributes={"email": candidate.email.strip().lower()}
            )
            message = render(
                self.settings,
                to=candidate.email,
                link=issued.url,
                expiry=describe_expiry(self.links.ttl_for("verify_email")),
            )
        except Exception:
            release(self.users, candidate)
            raise
        try:
            self.sender.send(message)
        except EmailSendFailed as error:
            code = error_code(error)
            self.outcome.error_codes[code] = self.outcome.error_codes.get(code, 0) + 1
            if definitely_refused(error):
                release(self.users, candidate)
                return "refused"
            return "unconfirmed"
        return "sent"


def build_settings(environment: str) -> tuple[IdentitySettings, str]:
    """The identity settings and table prefix for a deployed environment.

    Both derive from the environment name alone, ignoring any local `FRONTEND_URL` or
    `DYNAMODB_TABLE_PREFIX`, so links always point at the environment whose tables are read.

    Args:
        environment: `staging` or `production`.

    Returns:
        The identity settings and the DynamoDB table prefix.
    """
    from webbpulse.identity import IdentitySettings  # noqa: PLC0415

    from app.common.core.config import Settings  # noqa: PLC0415
    from app.common.email.delivery import CONFIGURATION_SET  # noqa: PLC0415

    app = Settings(APP_ENVIRONMENT=environment, FRONTEND_URL="", API_URL="", DYNAMODB_TABLE_PREFIX="")
    host = urlparse(app.frontend_base_url).hostname
    identity = IdentitySettings(
        environment=environment,
        issuer=f"{app.api_base_url}/api/auth",
        audience="carmodpicker-api",
        signing_key_arns=["unused-this-script-signs-nothing"],
        frontend_base_url=app.frontend_base_url,
        product_name="CarModPicker",
        support_email=f"support@{host}",
        email_from=f"no-reply@{host}",
        ses_configuration_set=CONFIGURATION_SET,
    )
    return identity, app.dynamodb_table_prefix


def report_selection(selection: Selection) -> None:
    """Print the selection's counts, naming no user.

    Args:
        selection: The selection.
    """
    print(f"  user rows scanned: {selection.scanned}")
    print(f"  unverified accounts in the window: {selection.unverified}")
    print(f"    without a password: {selection.without_password}")
    print(f"    already mailed: {selection.already_sent}")
    print(f"    suppressed by SES: {selection.suppressed}")
    print(f"    pending: {len(selection.pending)}")


def report_outcome(outcome: Outcome) -> None:
    """Print a sending run's counts, naming no user.

    Args:
        outcome: The run's counts.
    """
    print(f"  sent: {outcome.sent}")
    print(f"  skipped, no longer owed: {outcome.skipped}")
    print(f"  refused by SES: {outcome.refused}")
    print(f"  unconfirmed: {outcome.unconfirmed}")
    for code, count in sorted(outcome.error_codes.items()):
        print(f"    {code}: {count}", file=sys.stderr)
    if outcome.stopped:
        print(f"  STOPPED: {outcome.stopped}", file=sys.stderr)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line; the run is a dry run unless `--send` is passed.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        The parsed arguments, with `window` and `limits` built from them.
    """
    defaults = Limits()
    parser = argparse.ArgumentParser(
        description="Mail fresh verification links to unverified password accounts. Dry run unless --send is passed."
    )
    parser.add_argument("--environment", required=True, choices=("staging", "production"))
    parser.add_argument("--created-from", required=True, type=date.fromisoformat, help="first UTC day, YYYY-MM-DD")
    parser.add_argument("--created-through", required=True, type=date.fromisoformat, help="last UTC day, inclusive")
    parser.add_argument("--region", default=DEFAULT_REGION, help=f"AWS region (default: {DEFAULT_REGION})")
    parser.add_argument("--send", action="store_true", help="actually send; without it only counts are printed")
    parser.add_argument("--expect", type=int, help="the pending count the dry run printed; required with --send")
    parser.add_argument("--per-minute", type=int, default=defaults.per_minute, help="send rate cap")
    parser.add_argument("--batch-size", type=int, default=defaults.batch_size, help="sends between feedback checks")
    parser.add_argument("--settle-seconds", type=int, default=defaults.settle_seconds, help="wait before each check")
    parser.add_argument("--max-bounce-rate", type=float, default=defaults.bounce_rate)
    parser.add_argument("--max-complaint-rate", type=float, default=defaults.complaint_rate)
    args = parser.parse_args(argv)
    if args.send and args.expect is None:
        parser.error("--send needs --expect, the pending count a dry run printed")
    try:
        args.window = Window.from_dates(args.created_from, args.created_through)
        args.limits = Limits(
            per_minute=args.per_minute,
            batch_size=args.batch_size,
            settle_seconds=args.settle_seconds,
            bounce_rate=args.max_bounce_rate,
            complaint_rate=args.max_complaint_rate,
        )
    except ValueError as error:
        parser.error(str(error))
    return args


def main(argv: list[str] | None = None) -> int:
    """Count the pending users and, with `--send`, mail them.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        0 when everything asked for was done, else 1.
    """
    import boto3  # noqa: PLC0415
    from webbpulse.dynamodb import Repository  # noqa: PLC0415
    from webbpulse.identity import dynamo_stores  # noqa: PLC0415
    from webbpulse.identity.email import SesV2EmailSender  # noqa: PLC0415
    from webbpulse.identity.verification import LinkService  # noqa: PLC0415

    args = parse_args(argv)
    settings, prefix = build_settings(args.environment)
    users = Repository(USERS.logical_name, prefix=prefix, region_name=args.region)
    stores = dynamo_stores(prefix, region_name=args.region)
    if stores.credentials is None or stores.identity_tokens is None:
        msg = "The identity package built no credential or token store."
        raise RuntimeError(msg)
    client = boto3.client("sesv2", region_name=args.region)
    feedback = SuppressionFeedback(client)

    print(f"verification resend, {args.environment} ({'sending' if args.send else 'dry run, nothing sent'})")
    selection = select(users, stores.credentials, args.window, feedback.suppressed())
    report_selection(selection)
    if not args.send:
        return 0
    if len(selection.pending) != args.expect:
        print(f"  REFUSED: --expect {args.expect} does not match the pending count", file=sys.stderr)
        return 1

    campaign = Campaign(
        users=users,
        links=LinkService(settings, stores.identity_tokens),
        settings=settings,
        sender=SesV2EmailSender.from_settings(settings, client),
        feedback=feedback,
        limits=args.limits,
    )
    try:
        campaign.run(selection.pending, selection.mailed)
    finally:
        report_outcome(campaign.outcome)
    return 1 if campaign.outcome.stopped or campaign.outcome.refused or campaign.outcome.unconfirmed else 0


if __name__ == "__main__":
    raise SystemExit(main())
