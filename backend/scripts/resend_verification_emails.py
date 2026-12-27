"""Mail one fresh verification link to password accounts that never received one.

Written for CAR-184: while SES was in the sandbox, sign-up created the account but the
verification email was refused, so those people cannot sign in. The link comes from the
identity package's own `LinkService`, bound to the address it is mailed to, and the
existing `/verify-email` page spends it. This script never writes `email_verified`:
only a clicked link does. A link lasts the package's usual 24 hours, its maximum, and the
page an expired one opens mails another.

Dry run by default: it sends nothing until `--send`, which also needs `--expect N`, the
pending count the dry run printed. Both refuse a count above `MAX_PENDING`. Output is
counts only, never an address, a user id, a message id or a link.

One email per person, ever: the last thing before each send is a conditional write of
`verification_resent_at` on the user's row, which every later run skips. The claim is
released only when SES answered with one of `REFUSAL_CODES`. After a crash, a timeout or any
other answer it stays, because a missed email is better than two.

One batch per run: at most 10 users when nobody has been mailed yet, else at most 25. A
batch does not start until every earlier send's result can be read, meaning the settle time
has passed since the last send and the outcome log holds an event for every message id. A send
with no recorded message id can never be matched, so it holds the next batch for
`UNRECORDED_WAIT`. Nothing is selected or sent after `CAMPAIGN_ENDS`, or once the API logs
no longer reach back to `--mail-working-since`, whichever comes first.

Anyone the API issued a verification link to since `--mail-working-since` is skipped,
because that email could be delivered. This is read from the API's logs, so the script
stops when they cannot be read or no longer reach back that far.

Bounces and complaints are matched to this script's own sends in two ways: by message id
in the outcome log that Terraform's `ses_outcomes.tf` fills, and by address in the SES
account suppression list. They are checked before the first send, after the run's first
message and after its last one. The counts cover every send of every run, and no option
changes the limits, so a stopped campaign stays stopped until a reviewed change to this file.
No outcome for a whole batch, or feedback that cannot be read, also stops it.

`--report` only reads, and prints how many sends were delivered, bounced and confirmed.

`--alert-test` mails nobody: it sends one message to the SES bounce simulator through the
transactional configuration set, so the bounce alert can be seen to fire (CAR-195).

Credentials: `.github/workflows/verification-campaign.yml` runs every mode as
`carmodpicker-<env>-verification-campaign`, a role that can do only what this script does.
Send only through that workflow, never with an administrator profile. A dry run and
`--report` only read, so `CarModPicker-<Env>/AgentToolkit` can run them locally.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from botocore.exceptions import BotoCoreError, ClientError
from webbpulse.email_layout import EmailLink, Paragraph
from webbpulse.identity.email import EmailSendFailed, email_brand, render_branded
from webbpulse.identity.flows import PASSWORD_CREDENTIAL_TYPE

from app.common.db.dynamo.serialization import UNIQUE_KEY_PREFIX, encode_datetime
from app.common.db.dynamo.tables import USERS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable, Collection, Iterator, Mapping, Sequence

    from mypy_boto3_sesv2 import SESV2Client
    from webbpulse.dynamodb import Repository
    from webbpulse.identity import IdentitySettings
    from webbpulse.identity.email import EmailMessage, EmailSender
    from webbpulse.identity.storage import CredentialStore
    from webbpulse.identity.verification import LinkService

LEDGER_FIELD: Final = "verification_resent_at"
MESSAGE_FIELD: Final = "verification_resent_message_id"
DEFAULT_REGION: Final = "us-west-2"
SIMULATED_BOUNCE: Final = "bounce@simulator.amazonses.com"

MAX_PENDING: Final = 120
"""More pending users than this means the window or the data is not what was approved."""

MAX_PER_MINUTE: Final = 60
MAX_FIRST_BATCH: Final = 10
MAX_BATCH_SIZE: Final = 25
MIN_SETTLE_SECONDS: Final = 60

MAX_CONSECUTIVE_FAILURES: Final = 3
SERVER_ERROR: Final = 500

REFUSAL_CODES: Final = frozenset(
    {
        "AccessDeniedException",
        "AccountSuspendedException",
        "BadRequestException",
        "LimitExceededException",
        "MailFromDomainNotVerifiedException",
        "MessageRejected",
        "NotFoundException",
        "SendingPausedException",
        "TooManyRequestsException",
    }
)
"""The answers that prove SES did not take a message: its documented `SendEmail` errors, and a denied permission."""

CAMPAIGN_ENDS: Final = datetime(2027, 1, 3, 20, 58, tzinfo=UTC)
"""Nobody is selected or mailed from this instant on, whatever the command line says."""

API_LOG_RETENTION: Final = timedelta(days=7)

UNRECORDED_WAIT: Final = timedelta(hours=24)
"""Longer than SES keeps trying to deliver, so a hard bounce is on the suppression list by then."""

LINK_ISSUED_EVENT: Final = "email.verification_sent"
OUTCOME_TYPES: Final = frozenset({"Delivery", "Bounce", "Complaint", "Reject"})
REQUIRED_REASONS: Final = frozenset({"BOUNCE", "COMPLAINT"})

SendResult = Literal["sent", "skipped", "refused", "unconfirmed"]


def utc_now() -> datetime:
    """The current time.

    Returns:
        The time, in UTC.
    """
    return datetime.now(UTC)


def deadline(mail_working_since: datetime | None = None) -> datetime:
    """When the campaign ends.

    Args:
        mail_working_since: When mail began to be delivered, if the run selects users.

    Returns:
        `CAMPAIGN_ENDS`, or the instant the API logs stop reaching back far enough if sooner.
    """
    if mail_working_since is None:
        return CAMPAIGN_ENDS
    return min(CAMPAIGN_ENDS, mail_working_since + API_LOG_RETENTION)


class LogsUnavailableError(RuntimeError):
    """The logs cannot answer the question asked of them. The message names no user."""


class LogsClient(Protocol):
    """The two CloudWatch Logs calls this script makes."""

    def describe_log_groups(self, **kwargs: Any) -> Mapping[str, Any]:
        """List log groups by name prefix."""
        ...

    def filter_log_events(self, **kwargs: Any) -> Mapping[str, Any]:
        """Read one page of a log group's events."""
        ...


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


@dataclass(frozen=True, slots=True)
class Mailed:
    """One user this script has mailed.

    Attributes:
        email: The address, lowercased.
        message_id: The SES message id, or empty when the send's outcome is unknown.
        sent_at: When the send was claimed.
        confirmed: Whether the account is verified now.
    """

    email: str = field(repr=False)
    message_id: str
    sent_at: datetime
    confirmed: bool = False


@dataclass(slots=True)
class Selection:
    """Who a run would mail, and the counts that explain it.

    Attributes:
        pending: The users to mail, in id order.
        mailed: Every user this script has mailed before, in any window.
        scanned: How many user rows the table holds.
        unverified: How many enabled, unverified accounts the window holds.
        other_sign_in: How many of those have no password credential.
        already_sent: How many of those an earlier run mailed.
        suppressed: How many of those SES would refuse to deliver to.
        has_working_link: How many of those were issued a link since mail began to work.
    """

    pending: list[Candidate] = field(default_factory=list)
    mailed: list[Mailed] = field(default_factory=list)
    scanned: int = 0
    unverified: int = 0
    other_sign_in: int = 0
    already_sent: int = 0
    suppressed: int = 0
    has_working_link: int = 0


@dataclass(frozen=True, slots=True)
class Tally:
    """What became of every message this script has sent.

    Attributes:
        mailed: Users mailed, including sends with an unknown outcome.
        delivered: Messages the recipient's server accepted.
        bounced: Users whose message bounced or was rejected.
        complained: Users who marked the message as spam.
        confirmed: Users whose account is verified now.
    """

    mailed: int
    delivered: int
    bounced: int
    complained: int
    confirmed: int


@dataclass(frozen=True, slots=True)
class Limits:
    """How fast a run sends and when it stops.

    Attributes:
        per_minute: The most sends started in a minute.
        first_batch: The most users one run mails when nobody has been mailed yet.
        batch_size: The most users one run mails after that.
        settle_seconds: How long to wait for bounces before each check.
        first_batch_bounces: The bounces that stop the run while no more than
            `first_batch` users have been mailed.
        min_bounces: The fewest bounces that can stop it after that.
        bounce_rate: The share of mailed users that must be passed as well.
        max_complaints: The complaints tolerated.
    """

    per_minute: int = 10
    first_batch: int = 10
    batch_size: int = 25
    settle_seconds: int = 120
    first_batch_bounces: int = 2
    min_bounces: int = 2
    bounce_rate: float = 0.05
    max_complaints: int = 0

    def __post_init__(self) -> None:
        """Refuse a rate or batch over its cap, and thresholds that mean nothing.

        Raises:
            ValueError: When a limit is outside its allowed range.
        """
        if not 1 <= self.per_minute <= MAX_PER_MINUTE:
            msg = f"The send rate must be 1 to {MAX_PER_MINUTE} a minute."
            raise ValueError(msg)
        if not 1 <= self.first_batch <= MAX_FIRST_BATCH:
            msg = f"The first batch must be 1 to {MAX_FIRST_BATCH}."
            raise ValueError(msg)
        if not 1 <= self.batch_size <= MAX_BATCH_SIZE:
            msg = f"The batch size must be 1 to {MAX_BATCH_SIZE}."
            raise ValueError(msg)
        if self.settle_seconds < MIN_SETTLE_SECONDS:
            msg = f"The settle time must be at least {MIN_SETTLE_SECONDS} seconds."
            raise ValueError(msg)
        if self.first_batch_bounces < 1 or self.min_bounces < 1 or self.max_complaints < 0:
            msg = "The bounce counts must be at least 1 and the complaint count at least 0."
            raise ValueError(msg)
        if not 0 <= self.bounce_rate < 1:
            msg = "The bounce rate must be 0 to 1."
            raise ValueError(msg)

    @property
    def interval(self) -> float:
        """The seconds between two sends."""
        return 60 / self.per_minute

    def batch_for(self, mailed: int) -> int:
        """The most users this run may mail.

        Args:
            mailed: How many users are already marked as mailed, by any run.

        Returns:
            The first batch's size when nobody is, else the later size.
        """
        return self.batch_size if mailed else self.first_batch

    def breach(self, tally: Tally) -> str:
        """Which threshold a tally has crossed, or empty.

        Args:
            tally: The counts over every send so far.

        Returns:
            The breach as counts.
        """
        if tally.complained > self.max_complaints:
            return f"complaints: {tally.complained} of {tally.mailed} mailed"
        if tally.mailed <= self.first_batch:
            over = tally.bounced >= self.first_batch_bounces
        else:
            over = tally.bounced >= self.min_bounces and tally.bounced > self.bounce_rate * tally.mailed
        return f"bounces: {tally.bounced} of {tally.mailed} mailed" if over else ""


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


@dataclass(frozen=True, slots=True)
class Report:
    """What the SES events about one message said.

    Attributes:
        kinds: The event types.
        configuration_sets: The configuration sets the events named, normally one.
    """

    kinds: set[str] = field(default_factory=set)
    configuration_sets: set[str] = field(default_factory=set)


class LogReader:
    """Reads whole answers out of CloudWatch log groups, or says that it cannot."""

    def __init__(self, client: LogsClient) -> None:
        """Bind to a CloudWatch Logs client.

        Args:
            client: The client for the environment's account.
        """
        self._client = client

    def _messages(self, group: str, since: datetime, pattern: str = "") -> Iterator[str]:
        """Every message a log group holds from an instant on.

        Args:
            group: The log group's name.
            since: The first instant to read.
            pattern: A CloudWatch filter pattern, or empty for every event.

        Yields:
            Each message.

        Raises:
            LogsUnavailableError: When the group cannot be read.
        """
        request: dict[str, Any] = {"logGroupName": group, "startTime": int(since.timestamp() * 1000)}
        if pattern:
            request["filterPattern"] = pattern
        while True:
            try:
                page = self._client.filter_log_events(**request)
            except (ClientError, BotoCoreError) as error:
                msg = f"the logs could not be read ({error_code(error)})"
                raise LogsUnavailableError(msg) from error
            for event in page.get("events", []):
                yield str(event["message"])
            if not page.get("nextToken"):
                return
            request["nextToken"] = page["nextToken"]

    def _require_reach(self, group: str, since: datetime, now: datetime) -> None:
        """Refuse a log group that no longer holds, or never held, an instant.

        Args:
            group: The log group's name.
            since: The instant it must still hold.
            now: The current time.

        Raises:
            LogsUnavailableError: When the group is missing, unreadable, younger than the
                instant, or has expired it.
        """
        try:
            groups = self._client.describe_log_groups(logGroupNamePrefix=group).get("logGroups", [])
        except (ClientError, BotoCoreError) as error:
            msg = f"the logs could not be read ({error_code(error)})"
            raise LogsUnavailableError(msg) from error
        found = next((entry for entry in groups if entry.get("logGroupName") == group), None)
        if found is None:
            msg = "the API log group does not exist"
            raise LogsUnavailableError(msg)
        oldest = datetime.fromtimestamp(found["creationTime"] / 1000, tz=UTC)
        if found.get("retentionInDays"):
            oldest = max(oldest, now - timedelta(days=found["retentionInDays"]))
        if since < oldest:
            msg = "the API logs do not reach back to --mail-working-since"
            raise LogsUnavailableError(msg)

    def users_issued_links(self, group: str, since: datetime, *, now: datetime) -> set[str]:
        """The users the API issued a verification link to from an instant on.

        Args:
            group: The API's log group.
            since: When mail began to be delivered.
            now: The current time.

        Returns:
            The user ids.

        Raises:
            LogsUnavailableError: When the logs cannot be read, do not reach back that far, hold
                nothing at all, or hold a link event that names no user.
        """
        self._require_reach(group, since, now)
        if next(self._messages(group, since), None) is None:
            msg = "the API logs hold nothing since --mail-working-since"
            raise LogsUnavailableError(msg)
        found: set[str] = set()
        for message in self._messages(group, since, f'{{ $.event = "{LINK_ISSUED_EVENT}" }}'):
            try:
                found.add(str(json.loads(message)["user_id"]))
            except (ValueError, KeyError, TypeError) as error:
                msg = "the API logs hold a verification event that names no user"
                raise LogsUnavailableError(msg) from error
        return found

    def outcomes(self, group: str, since: datetime) -> dict[str, Report]:
        """What SES reported about each message from an instant on.

        Args:
            group: The outcome log group, holding one `<type> <message id> <configuration set>`
                per event.
            since: The first instant to read.

        Returns:
            The report on each message, by message id.

        Raises:
            LogsUnavailableError: When the group cannot be read.
        """
        found: dict[str, Report] = {}
        for message in self._messages(group, since):
            kind, _, rest = message.strip().partition(" ")
            message_id, _, configuration_set = rest.partition(" ")
            if kind in OUTCOME_TYPES and message_id:
                report = found.setdefault(message_id, Report())
                report.kinds.add(kind)
                report.configuration_sets.add(configuration_set)
        return found


class Feedback:
    """Deliveries, bounces and complaints of this script's own messages."""

    def __init__(self, client: SESV2Client, logs: LogReader, outcome_group: str) -> None:
        """Bind to the account mail is sent from.

        Args:
            client: The SES v2 client.
            logs: The log reader.
            outcome_group: The log group SES outcomes are written to.
        """
        self._client = client
        self._logs = logs
        self._outcome_group = outcome_group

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

    def outcomes(self, mailed: Collection[Mailed], *, now: datetime) -> dict[str, Report]:
        """What SES reported about each message since the first of these sends.

        Args:
            mailed: The users mailed.
            now: The current time, read from when nobody was mailed, which still proves
                the log can be read.

        Returns:
            The report on each message, by message id.
        """
        first = min((entry.sent_at for entry in mailed), default=now)
        return self._logs.outcomes(self._outcome_group, first - timedelta(minutes=1))

    def unreadable(
        self, mailed: Collection[Mailed], outcomes: Mapping[str, Report], *, now: datetime, settle: timedelta
    ) -> int:
        """Count the sends whose result cannot be read yet.

        Args:
            mailed: The users mailed.
            outcomes: The report on each message, by message id.
            now: The current time.
            settle: How long after a send its result may still be on its way.

        Returns:
            The sends still inside the settle time, plus those with a message id that has no
            event, plus those with no message id made less than `UNRECORDED_WAIT` ago.
        """
        return sum(
            now - entry.sent_at < (settle if entry.message_id else UNRECORDED_WAIT)
            or bool(entry.message_id and entry.message_id not in outcomes)
            for entry in mailed
        )

    def tally(self, mailed: Collection[Mailed], outcomes: Mapping[str, Report]) -> Tally:
        """Count what became of every send, from both sources.

        Args:
            mailed: The users mailed.
            outcomes: The report on each message, by message id.

        Returns:
            The counts, each user counted at most once in each.
        """
        suppressed = self.suppressed()
        kinds = [outcomes.get(entry.message_id, Report()).kinds for entry in mailed]
        reasons = [suppressed.get(entry.email) for entry in mailed]
        return Tally(
            mailed=len(mailed),
            delivered=sum("Delivery" in kind for kind in kinds),
            bounced=sum(
                bool(kind & {"Bounce", "Reject"}) or reason == "BOUNCE"
                for kind, reason in zip(kinds, reasons, strict=True)
            ),
            complained=sum(
                "Complaint" in kind or reason == "COMPLAINT" for kind, reason in zip(kinds, reasons, strict=True)
            ),
            confirmed=sum(entry.confirmed for entry in mailed),
        )


def ledger_entry(row: Mapping[str, Any]) -> Mailed | None:
    """Read a users row's record of this script's send.

    Args:
        row: The users row.

    Returns:
        The record, or None when the script never mailed this user.
    """
    if not row.get(LEDGER_FIELD):
        return None
    return Mailed(
        email=str(row.get("email") or "").lower(),
        message_id=str(row.get(MESSAGE_FIELD) or ""),
        sent_at=datetime.fromisoformat(str(row[LEDGER_FIELD])),
        confirmed=bool(row.get("email_verified")),
    )


def select(
    users: Repository,
    credentials: CredentialStore,
    window: Window,
    *,
    suppressed: Collection[str],
    linked: Collection[str],
) -> Selection:
    """Find the unverified password accounts created in a window.

    Args:
        users: The users table.
        credentials: The identity `credentials` store.
        window: The creation times to include.
        suppressed: The addresses SES will not deliver to, lowercased.
        linked: The ids of users issued a link since mail began to work.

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
        entry = ledger_entry(row)
        if entry is not None:
            selection.mailed.append(entry)
        if not email or not _is_locked_out(row) or not window.contains(row.get("created_at")):
            continue
        selection.unverified += 1
        user_id = str(row[USERS.partition_key.name])
        if credentials.get(user_id, PASSWORD_CREDENTIAL_TYPE) is None:
            selection.other_sign_in += 1
        elif entry is not None:
            selection.already_sent += 1
        elif email.lower() in suppressed:
            selection.suppressed += 1
        elif user_id in linked:
            selection.has_working_link += 1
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


def record_message(users: Repository, candidate: Candidate, message_id: str) -> None:
    """Keep the SES message id beside the claim, so any later run can match its events.

    Args:
        users: The users table.
        candidate: The user just mailed.
        message_id: The id SES answered.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415

    users.update(
        {USERS.partition_key.name: candidate.user_id},
        update_expression="SET #message = :message",
        expression_names={"#message": MESSAGE_FIELD},
        expression_values={":message": message_id},
        condition=Attr(LEDGER_FIELD).exists(),
    )


def release(users: Repository, candidate: Candidate, *, claimed_at: datetime) -> None:
    """Remove this run's own claim on a message SES refused, so a later run retries it.

    Args:
        users: The users table.
        candidate: The user whose claim to remove.
        claimed_at: The time the claim recorded.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415
    from webbpulse.dynamodb import ConditionFailed  # noqa: PLC0415

    try:
        users.update(
            {USERS.partition_key.name: candidate.user_id},
            update_expression="REMOVE #ledger",
            expression_names={"#ledger": LEDGER_FIELD},
            condition=Attr(LEDGER_FIELD).eq(encode_datetime(claimed_at)) & Attr(MESSAGE_FIELD).not_exists(),
        )
    except ConditionFailed:
        return


def render(settings: IdentitySettings, *, to: str, link: str) -> EmailMessage:
    """Render the one email this script sends, in the words approved on CAR-184.

    Args:
        settings: The identity settings naming the product and its frontend.
        to: The recipient.
        link: The verification link.

    Returns:
        The rendered message.
    """
    return render_branded(
        email_brand(settings),
        to=to,
        subject=f"Confirm your {settings.product_name} email address",
        preheader="",
        blocks=[
            Paragraph(
                "You signed up for CarModPicker, but a problem on our side meant your confirmation email never"
                " arrived. Sorry about that. ",
                EmailLink("Use this link", link),
                " to confirm your address and finish signing up. If you didn't sign up, you can ignore this email"
                " and we won't contact you again about it.",
            )
        ],
        tags={"purpose": "verify_email_resend"},
    )


def send_alert_test(settings: IdentitySettings, sender: EmailSender) -> int:
    """Send one message to the SES bounce simulator, which mails no person.

    Args:
        settings: The identity settings naming the product.
        sender: The sender bound to the transactional configuration set.

    Returns:
        0 when SES accepted the message, else 1.
    """
    message = render_branded(
        email_brand(settings),
        to=SIMULATED_BOUNCE,
        subject=f"{settings.product_name} bounce alert test",
        preheader="",
        blocks=[Paragraph("This message tests the bounce alert. It is addressed to the SES mailbox simulator.")],
        tags={"purpose": "bounce_alert_test"},
    )
    try:
        sender.send(message)
    except EmailSendFailed as error:
        print(f"  STOPPED: the simulated bounce was not accepted ({error_code(error)})", file=sys.stderr)
        return 1
    print("  simulated bounces sent: 1")
    return 0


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
        True for a 4xx answer from SES with one of `REFUSAL_CODES`. A server error, a
        timeout, a dropped connection or any other code is False, since the message may
        have gone.
    """
    cause = error.__cause__
    if not isinstance(cause, ClientError):
        return False
    status = cause.response.get("ResponseMetadata", {}).get("HTTPStatusCode", SERVER_ERROR)
    return status < SERVER_ERROR and error_code(error) in REFUSAL_CODES


@dataclass(slots=True)
class Campaign:
    """One sending run, of one batch, over a selection.

    Attributes:
        users: The users table, which also holds the ledger.
        links: The identity package's link service.
        settings: The identity settings the email renders with.
        sender: The sender for the account's SES identity.
        feedback: The delivery, bounce and complaint reader.
        limits: The send rate, the batch sizes and the stop thresholds.
        ends: The instant from which nothing is sent.
        sleep: Waits a number of seconds.
        clock: The current time, for the ledger.
        mailed: Every user mailed by any run, extended as this one sends.
        outcome: The run's counts so far.
        canary: The id of the first message this run sent, or empty before it.
    """

    users: Repository
    links: LinkService
    settings: IdentitySettings
    sender: EmailSender
    feedback: Feedback
    limits: Limits
    ends: datetime = CAMPAIGN_ENDS
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], datetime] = utc_now
    mailed: list[Mailed] = field(default_factory=list)
    outcome: Outcome = field(default_factory=Outcome)
    canary: str = ""

    def run(self, pending: Sequence[Candidate]) -> Outcome:
        """Mail one batch of the pending users, pausing for feedback after the first and the last.

        Args:
            pending: The users still to mail, of whom at most one batch is mailed.

        Returns:
            The run's counts, with `stopped` set when it did not start or ended early.
        """
        if self._must_stop(batch_start=len(self.mailed), settled=True):
            return self.outcome
        batch = pending[: self.limits.batch_for(len(self.mailed))]
        failures = 0
        unchecked = len(self.mailed)
        canary_checked = False
        for index, candidate in enumerate(batch):
            if self.canary and not canary_checked:
                canary_checked = True
                self.sleep(max(float(self.limits.settle_seconds), self.limits.interval))
                if self._must_stop(batch_start=unchecked):
                    return self.outcome
                unchecked = len(self.mailed)
            elif index:
                self.sleep(self.limits.interval)
            if self.clock() >= self.ends:
                self.outcome.stopped = "the campaign has ended"
                return self.outcome
            result = self._attempt(candidate)
            setattr(self.outcome, result, getattr(self.outcome, result) + 1)
            failures = failures + 1 if result in {"refused", "unconfirmed"} else 0
            if failures >= MAX_CONSECUTIVE_FAILURES:
                self.outcome.stopped = f"{failures} sends in a row failed"
                return self.outcome
            if result == "unconfirmed" and not self.canary:
                self.outcome.stopped = "the first message could not be confirmed"
                return self.outcome
        if len(self.mailed) > unchecked:
            self.sleep(float(self.limits.settle_seconds))
            self._must_stop(batch_start=unchecked)
        return self.outcome

    def _must_stop(self, *, batch_start: int, settled: bool = False) -> bool:
        """Read the feedback on every send so far and record a reason to stop.

        Args:
            batch_start: Where in `mailed` the sends since the last check begin.
            settled: Whether every send's result must be readable, as before a new batch.

        Returns:
            True when a threshold is crossed, or feedback is missing or unreadable.
        """
        try:
            self.outcome.stopped = self.feedback.problem() or self._verdict(self.mailed[batch_start:], settled=settled)
        except LogsUnavailableError as error:
            self.outcome.stopped = str(error)
        except (ClientError, BotoCoreError) as error:
            self.outcome.stopped = f"SES feedback could not be read ({error_code(error)})"
        return bool(self.outcome.stopped)

    def _verdict(self, batch: Sequence[Mailed], *, settled: bool) -> str:
        """Why the feedback on every send so far means stopping, or empty.

        Args:
            batch: The sends since the last check.
            settled: Whether every send's result must be readable.

        Returns:
            The crossed threshold, that results are still missing, that a whole batch drew no
            outcome, or that the events on the run's first message do not name the expected
            configuration set.
        """
        now = self.clock()
        outcomes = self.feedback.outcomes(self.mailed, now=now)
        breach = self.limits.breach(self.feedback.tally(self.mailed, outcomes))
        if breach:
            return breach
        if settled:
            settle = timedelta(seconds=self.limits.settle_seconds)
            waiting = self.feedback.unreadable(self.mailed, outcomes, now=now, settle=settle)
            if waiting:
                return f"the results of {waiting} earlier sends cannot be read yet"
        if batch and not any(entry.message_id in outcomes for entry in batch):
            return "SES reported no outcome for any message in the last batch"
        if self.canary:
            seen = outcomes.get(self.canary, Report()).configuration_sets
            if seen != {self.settings.ses_configuration_set}:
                return "SES events do not show the expected configuration set on the first message"
        return ""

    def _attempt(self, candidate: Candidate) -> SendResult:
        """Prepare one user's email, claim the user and send it.

        The claim is the last step before the send, so a failure before it owes nothing and a
        crash after it leaves the user marked.

        Args:
            candidate: The user to mail.

        Returns:
            What happened.
        """
        issued = self.links.issue(
            candidate.user_id,
            "verify_email",
            attributes={"email": candidate.email.strip().lower()},
            mailed=False,
        )
        message = render(self.settings, to=candidate.email, link=issued.url)
        now = self.clock()
        if not claim(self.users, candidate, now=now):
            return "skipped"
        try:
            message_id = self.sender.send(message)
        except EmailSendFailed as error:
            code = error_code(error)
            self.outcome.error_codes[code] = self.outcome.error_codes.get(code, 0) + 1
            if definitely_refused(error):
                release(self.users, candidate, claimed_at=now)
                return "refused"
            message_id = ""
        self.mailed.append(Mailed(email=candidate.email.lower(), message_id=message_id, sent_at=now))
        if not message_id:
            return "unconfirmed"
        record_message(self.users, candidate, message_id)
        self.canary = self.canary or message_id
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
    print(f"    without a password: {selection.other_sign_in}")
    print(f"    already mailed: {selection.already_sent}")
    print(f"    suppressed by SES: {selection.suppressed}")
    print(f"    sent a working link since: {selection.has_working_link}")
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


def report_tally(tally: Tally) -> None:
    """Print what became of every send of every run, naming no user.

    Args:
        tally: The counts.
    """
    print("  all runs so far:")
    print(f"    mailed: {tally.mailed}")
    print(f"    delivered: {tally.delivered}")
    print(f"    bounced: {tally.bounced}")
    print(f"    complained: {tally.complained}")
    print(f"    confirmed: {tally.confirmed}")


def instant(value: str) -> datetime:
    """Parse a past instant that names its offset.

    Args:
        value: An ISO 8601 time, such as `2026-12-27T20:58:50Z`.

    Returns:
        The instant.

    Raises:
        ValueError: When it has no offset or is in the future.
    """
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None or moment > utc_now():
        msg = "The time must name its offset and be in the past."
        raise ValueError(msg)
    return moment


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line; the run is a dry run unless `--send` is passed.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        The parsed arguments, with `window` built from them.
    """
    parser = argparse.ArgumentParser(
        description="Mail fresh verification links to unverified password accounts. Dry run unless --send is passed."
    )
    parser.add_argument("--environment", required=True, choices=("staging", "production"))
    parser.add_argument("--created-from", type=date.fromisoformat, help="first UTC day, YYYY-MM-DD")
    parser.add_argument("--created-through", type=date.fromisoformat, help="last UTC day, inclusive")
    parser.add_argument(
        "--mail-working-since",
        type=instant,
        help="when mail began to be delivered; anyone issued a link since is skipped",
    )
    parser.add_argument("--region", default=DEFAULT_REGION, help=f"AWS region (default: {DEFAULT_REGION})")
    parser.add_argument("--report", action="store_true", help="only print what became of earlier sends")
    parser.add_argument("--alert-test", action="store_true", help="only send one message to the SES bounce simulator")
    parser.add_argument("--send", action="store_true", help="actually send; without it only counts are printed")
    parser.add_argument("--expect", type=int, help="the pending count the dry run printed; required with --send")
    args = parser.parse_args(argv)
    if args.report + args.alert_test + args.send > 1:
        parser.error("--report, --alert-test and --send cannot be combined")
    if args.report or args.alert_test:
        return args
    if None in (args.created_from, args.created_through, args.mail_working_since):
        parser.error("--created-from, --created-through and --mail-working-since are required to select users")
    if args.send and args.expect is None:
        parser.error("--send needs --expect, the pending count a dry run printed")
    try:
        args.window = Window.from_dates(args.created_from, args.created_through)
    except ValueError as error:
        parser.error(str(error))
    return args


def mailed_users(users: Repository) -> list[Mailed]:
    """Every user this script has ever mailed.

    Args:
        users: The users table.

    Returns:
        The records, in no particular order.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415

    rows = users.iter_scan(filter_expression=Attr(LEDGER_FIELD).exists(), consistent=True)
    return [entry for row in rows if (entry := ledger_entry(row)) is not None]


def report(users: Repository, feedback: Feedback) -> None:
    """Print what became of every send so far.

    Args:
        users: The users table.
        feedback: The delivery, bounce and complaint reader.
    """
    now = utc_now()
    mailed = mailed_users(users)
    outcomes = feedback.outcomes(mailed, now=now)
    report_tally(feedback.tally(mailed, outcomes))
    settle = timedelta(seconds=Limits().settle_seconds)
    print(f"    results not readable yet: {feedback.unreadable(mailed, outcomes, now=now, settle=settle)}")


def main(argv: list[str] | None = None) -> int:
    """Count the pending users and, with `--send`, mail them, or run a report or alert test.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        0 when everything asked for was done, else 1.
    """
    args = parse_args(argv)
    try:
        return run(args)
    except LogsUnavailableError as error:
        print(f"  STOPPED: {error}", file=sys.stderr)
    except (ClientError, BotoCoreError) as error:
        print(f"  STOPPED: AWS refused a request ({error_code(error)})", file=sys.stderr)
    except Exception as error:  # noqa: BLE001
        print(f"  STOPPED: unexpected {type(error).__name__}", file=sys.stderr)
    return 1


def run(args: argparse.Namespace) -> int:
    """Do what the parsed command line asks for.

    Mail goes through a client that never retries, since a retry after a timeout could
    deliver the same message twice.

    Args:
        args: The arguments from `parse_args`.

    Returns:
        0 when everything asked for was done, else 1.

    Raises:
        LogsUnavailableError: When the logs cannot say who has a working link.
    """
    import boto3  # noqa: PLC0415
    from botocore.config import Config  # noqa: PLC0415
    from webbpulse.dynamodb import Repository  # noqa: PLC0415
    from webbpulse.identity import dynamo_stores  # noqa: PLC0415
    from webbpulse.identity.email import SesV2EmailSender  # noqa: PLC0415
    from webbpulse.identity.verification import LinkService  # noqa: PLC0415

    ends = deadline(args.mail_working_since)
    if not args.report and utc_now() >= ends:
        print(f"  REFUSED: the campaign ended at {ends.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}", file=sys.stderr)
        return 1

    settings, prefix = build_settings(args.environment)
    single_attempt = Config(retries={"total_max_attempts": 1})
    sender = SesV2EmailSender.from_settings(
        settings, boto3.client("sesv2", region_name=args.region, config=single_attempt)
    )
    if args.alert_test:
        print(f"verification resend, {args.environment} (alert test, no user mailed)")
        return send_alert_test(settings, sender)

    users = Repository(USERS.logical_name, prefix=prefix, region_name=args.region)
    stores = dynamo_stores(prefix, region_name=args.region)
    if stores.credentials is None or stores.identity_tokens is None:
        msg = "The identity package built no credential or token store."
        raise RuntimeError(msg)
    client = boto3.client("sesv2", region_name=args.region)
    logs = LogReader(boto3.client("logs", region_name=args.region))
    feedback = Feedback(client, logs, f"/aws/events/{prefix}-ses-outcomes")

    if args.report:
        print(f"verification resend, {args.environment} (report, nothing sent)")
        report(users, feedback)
        return 0

    print(f"verification resend, {args.environment} ({'sending' if args.send else 'dry run, nothing sent'})")
    selection = select(
        users,
        stores.credentials,
        args.window,
        suppressed=feedback.suppressed(),
        linked=logs.users_issued_links(f"/aws/lambda/{prefix}-api", args.mail_working_since, now=utc_now()),
    )
    report_selection(selection)
    if len(selection.pending) > MAX_PENDING:
        print(f"  REFUSED: more than {MAX_PENDING} pending; stop and escalate to the hub", file=sys.stderr)
        return 1
    if not args.send:
        return 0
    if len(selection.pending) != args.expect:
        print(f"  REFUSED: --expect {args.expect} does not match the pending count", file=sys.stderr)
        return 1

    campaign = Campaign(
        users=users,
        links=LinkService(settings, stores.identity_tokens),
        settings=settings,
        sender=sender,
        feedback=feedback,
        limits=Limits(),
        ends=ends,
        sleep=time.sleep,
        clock=utc_now,
        mailed=selection.mailed,
    )
    try:
        campaign.run(selection.pending)
    finally:
        report_outcome(campaign.outcome)
    report(users, feedback)
    return 1 if campaign.outcome.stopped or campaign.outcome.refused or campaign.outcome.unconfirmed else 0


if __name__ == "__main__":
    raise SystemExit(main())
