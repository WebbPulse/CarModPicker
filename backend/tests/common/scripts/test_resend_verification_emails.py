"""`scripts/resend_verification_emails.py` against moto tables and a fake SES account."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import pytest
from botocore.exceptions import ClientError, ConnectionClosedError, ReadTimeoutError
from uuid6 import uuid7
from webbpulse.dynamodb import Repository, create_tables
from webbpulse.identity import IdentityFlows, IdentitySettings, InMemoryIdentityTokenStore, TokenService, dynamo_stores
from webbpulse.identity.email import RecordingEmailSender, SesV2EmailSender
from webbpulse.identity.storage import CREDENTIALS_TABLE, IDENTITY_TOKENS_TABLE, CredentialRecord
from webbpulse.identity.storage import TABLES as IDENTITY_TABLES
from webbpulse.identity.verification import LinkService

from app.common.db.dynamo import client as dynamo_client
from app.common.db.dynamo.tables import USERS
from app.common.db.dynamo.users import UserRepository
from app.domains.identity.identity_hooks import CarModPickerIdentityHooks
from scripts import resend_verification_emails as script
from tests.common.scripts.conftest import PREFIX, REGION, RecordedOperations

if TYPE_CHECKING:
    from collections.abc import Callable

    from mypy_boto3_sesv2 import SESV2Client
    from webbpulse.identity.storage import IdentityStores

WINDOW = script.Window.from_dates(date(2026, 9, 15), date(2026, 12, 22))
INSIDE = "2026-10-01T12:00:00.000000Z"
NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=2)
API_GROUP = f"/aws/lambda/{PREFIX}-api"
CONFIGURATION_SET = "carmodpicker-transactional"
OUTCOME_GROUP = f"/aws/events/{PREFIX}-ses-outcomes"
TOKEN = re.compile(r"token=([\w%.~-]+)")


@dataclass
class FakeSes:
    """An SES v2 client that records sends and answers a scripted suppression list.

    Attributes:
        suppressed: The suppression list, reason by address.
        reasons: The reasons the account suppresses.
        status: The account's enforcement status.
        sent: The recipients of accepted messages.
        bodies: The plain text of accepted messages.
        configuration_sets: The configuration set of each accepted message.
        failures: Exceptions the next sends raise, in order.
        on_send: Called with each accepted recipient.
        list_error: Raised by every suppression list read when set.
    """

    suppressed: dict[str, str] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=lambda: ["BOUNCE", "COMPLAINT"])
    status: str = "HEALTHY"
    sent: list[str] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)
    configuration_sets: list[str | None] = field(default_factory=list)
    failures: list[Exception] = field(default_factory=list)
    on_send: Callable[[str], object] | None = None
    list_error: Exception | None = None

    def send_email(self, **kwargs: Any) -> dict[str, str]:
        """Accept or refuse one message.

        Args:
            **kwargs: The `SendEmail` request.

        Returns:
            A message id.
        """
        if self.failures:
            raise self.failures.pop(0)
        address = kwargs["Destination"]["ToAddresses"][0]
        self.sent.append(address)
        self.configuration_sets.append(kwargs.get("ConfigurationSetName"))
        self.bodies.append(kwargs["Content"]["Simple"]["Body"]["Text"]["Data"])
        if self.on_send is not None:
            self.on_send(address)
        return {"MessageId": f"m-{len(self.sent)}"}

    def get_account(self) -> dict[str, Any]:
        """The account's health and suppression settings.

        Returns:
            The `GetAccount` answer.
        """
        return {
            "SendingEnabled": True,
            "EnforcementStatus": self.status,
            "SuppressionAttributes": {"SuppressedReasons": self.reasons},
        }

    def list_suppressed_destinations(self, **kwargs: Any) -> dict[str, Any]:
        """One entry of the suppression list per page, so paging is always exercised.

        Args:
            **kwargs: The request, with `NextToken` after the first page.

        Returns:
            The `ListSuppressedDestinations` answer.
        """
        if self.list_error is not None:
            raise self.list_error
        entries = sorted(self.suppressed.items())
        index = int(kwargs.get("NextToken", 0))
        page: dict[str, Any] = {
            "SuppressedDestinationSummaries": [
                {"EmailAddress": address, "Reason": reason} for address, reason in entries[index : index + 1]
            ]
        }
        if index + 1 < len(entries):
            page["NextToken"] = str(index + 1)
        return page


@dataclass
class FakeLogs:
    """A CloudWatch Logs client over scripted groups, one event per page.

    Attributes:
        messages: The messages each log group holds.
        created: When the API group was created.
        retention: The API group's retention in days, or None to keep everything.
        errors: Raised by reads of a group, by group name.
        requests: Every `FilterLogEvents` request.
    """

    messages: dict[str, list[str]] = field(
        default_factory=lambda: {API_GROUP: [json.dumps({"event": "http.request"})], OUTCOME_GROUP: []}
    )
    created: datetime = NOW - timedelta(days=90)
    retention: int | None = 7
    errors: dict[str, Exception] = field(default_factory=dict)
    requests: list[dict[str, Any]] = field(default_factory=list)

    def issued(self, user_id: str) -> None:
        """Log a verification link the API issued.

        Args:
            user_id: The user it was for.
        """
        self.messages[API_GROUP].append(json.dumps({"event": script.LINK_ISSUED_EVENT, "user_id": user_id}))

    def describe_log_groups(self, **kwargs: Any) -> dict[str, Any]:
        """The API log group, if it exists.

        Args:
            **kwargs: The request.

        Returns:
            The `DescribeLogGroups` answer.
        """
        if API_GROUP not in self.messages:
            return {"logGroups": []}
        group: dict[str, Any] = {"logGroupName": API_GROUP, "creationTime": int(self.created.timestamp() * 1000)}
        if self.retention is not None:
            group["retentionInDays"] = self.retention
        return {"logGroups": [group]}

    def filter_log_events(self, **kwargs: Any) -> dict[str, Any]:
        """One matching event per page, so paging is always exercised.

        Args:
            **kwargs: The request, with `nextToken` after the first page.

        Returns:
            The `FilterLogEvents` answer.
        """
        self.requests.append(kwargs)
        group = kwargs["logGroupName"]
        if group in self.errors:
            raise self.errors[group]
        wanted = script.LINK_ISSUED_EVENT if "filterPattern" in kwargs else ""
        messages = [message for message in self.messages[group] if wanted in message]
        index = int(kwargs.get("nextToken", 0))
        page: dict[str, Any] = {"events": [{"message": message} for message in messages[index : index + 1]]}
        if index + 1 < len(messages):
            page["nextToken"] = str(index + 1)
        return page


@dataclass
class Harness:
    """The script's collaborators over moto, with recorded sleeps.

    Attributes:
        users: The users table through the package repository.
        stores: The identity stores.
        settings: The identity settings.
        ses: The fake SES account.
        logs: The fake log groups.
        outcomes: What SES reports for each accepted message, by send number from 1;
            a message not named is delivered.
        reported_set: The configuration set SES events name.
        sleeps: Every wait the run asked for, each of which moves the clock on.
        elapsed: Time passed between runs.
    """

    users: Repository
    stores: IdentityStores
    settings: IdentitySettings
    ses: FakeSes = field(default_factory=FakeSes)
    logs: FakeLogs = field(default_factory=FakeLogs)
    outcomes: dict[int, str] = field(default_factory=dict)
    reported_set: str = CONFIGURATION_SET
    sleeps: list[float] = field(default_factory=list)
    elapsed: timedelta = timedelta()

    def now(self) -> datetime:
        """The time as the script sees it.

        Returns:
            The start time plus every wait since.
        """
        return NOW + self.elapsed + timedelta(seconds=sum(self.sleeps))

    def __post_init__(self) -> None:
        """Report an outcome for every message SES accepts."""
        self.ses.on_send = self.report_outcome

    def report_outcome(self, _address: str) -> None:
        """Write the outcome of the message just accepted, unless it is scripted as silent."""
        number = len(self.ses.sent)
        kind = self.outcomes.get(number, "Delivery")
        if kind:
            self.logs.messages[OUTCOME_GROUP].append(f"{kind} m-{number} {self.reported_set}".strip())

    def add(self, *, password: bool = True, **overrides: Any) -> str:
        """Write a users row, unverified and inside the window unless overridden.

        Args:
            password: Whether the account has a password credential.
            **overrides: Attributes to set on the row.

        Returns:
            The account's address.
        """
        user_id = str(uuid7())
        email = str(overrides.pop("email", f"{user_id}@example.com"))
        row: dict[str, Any] = {
            "id": user_id,
            "username": user_id,
            "email": email,
            "email_verified": False,
            "created_at": INSIDE,
        }
        self.users.put(row | overrides)
        if password:
            assert self.stores.credentials is not None
            self.stores.credentials.put(
                CredentialRecord(user_id=user_id, credential_type="password", secret="not-a-real-hash")
            )
        return email

    def row(self, email: str) -> dict[str, Any]:
        """The users row holding an address.

        Args:
            email: The address.

        Returns:
            The stored item.
        """
        return next(dict(item) for item in self.users.iter_scan() if item.get("email") == email)

    @property
    def reader(self) -> script.LogReader:
        """The log reader over the fake groups."""
        return script.LogReader(self.logs)

    @property
    def feedback(self) -> script.Feedback:
        """The feedback reader over the fake account and logs."""
        return script.Feedback(cast("SESV2Client", self.ses), self.reader, OUTCOME_GROUP)

    def select(self) -> script.Selection:
        """Run the selection over the default window.

        Returns:
            The selection.
        """
        assert self.stores.credentials is not None
        return script.select(
            self.users,
            self.stores.credentials,
            WINDOW,
            suppressed=self.feedback.suppressed(),
            linked=self.reader.users_issued_links(API_GROUP, SINCE, now=NOW),
        )

    def campaign(self, selection: script.Selection, **limits: Any) -> script.Campaign:
        """A campaign over the fakes.

        Args:
            selection: The selection whose earlier sends it counts.
            **limits: Overrides for `Limits`.

        Returns:
            The campaign.
        """
        assert self.stores.identity_tokens is not None
        return script.Campaign(
            users=self.users,
            links=LinkService(self.settings, self.stores.identity_tokens),
            settings=self.settings,
            sender=SesV2EmailSender.from_settings(self.settings, self.ses),
            feedback=self.feedback,
            limits=script.Limits(**limits),
            sleep=self.sleeps.append,
            clock=self.now,
            mailed=selection.mailed,
        )

    def send(self, **limits: Any) -> script.Outcome:
        """Select and send.

        Args:
            **limits: Overrides for `Limits`.

        Returns:
            The run's outcome.
        """
        selection = self.select()
        return self.campaign(selection, **limits).run(selection.pending)

    def tally(self) -> script.Tally:
        """What became of every send so far.

        Returns:
            The counts.
        """
        mailed = script.mailed_users(self.users)
        return self.feedback.tally(mailed, self.feedback.outcomes(mailed, now=NOW))


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hold the script's clock before the campaign's end, whenever the tests run."""
    monkeypatch.setattr(script, "utc_now", lambda: NOW)


@pytest.fixture
def harness(dynamo_tables: Any) -> Harness:
    """The users, credentials and identity-tokens tables, and a fake SES account."""
    needed = {CREDENTIALS_TABLE, IDENTITY_TOKENS_TABLE}
    specs = tuple(spec for spec in IDENTITY_TABLES if spec.logical_name in needed)
    create_tables(dynamo_client.get_resource().meta.client, specs, PREFIX, wait=False, allow_aws=True)
    settings, _ = script.build_settings("staging")
    return Harness(
        users=Repository(USERS.logical_name, prefix=PREFIX, region_name=REGION),
        stores=dynamo_stores(PREFIX, region_name=REGION),
        settings=settings,
    )


def client_error(code: str, status: int) -> ClientError:
    """An AWS error whose message quotes an address, as SES's do.

    Args:
        code: The error code.
        status: The HTTP status.

    Returns:
        The error.
    """
    return ClientError(
        {
            "Error": {"Code": code, "Message": "refused for secret-person@example.com"},
            "ResponseMetadata": {
                "HTTPStatusCode": status,
                "RequestId": "r",
                "HostId": "",
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            },
        },
        "SendEmail",
    )


@pytest.mark.parametrize(
    ("created_at", "inside"),
    [
        ("2026-09-14T23:59:59.999999Z", False),
        ("2026-09-15T00:00:00.000000Z", True),
        ("2026-12-22T23:59:59.999999Z", True),
        ("2026-12-23T00:00:00.000000Z", False),
        ("2026-09-15T01:00:00+02:00", False),
        ("2026-10-01T12:00:00", True),
        ("not a date", False),
        (None, False),
    ],
)
def test_window_covers_whole_utc_days(created_at: object, inside: bool) -> None:
    """Both named days are inside, their neighbours are not, and junk never matches."""
    assert WINDOW.contains(created_at) is inside


def test_window_refuses_reversed_dates() -> None:
    """A window that ends before it starts is an error, not an empty run."""
    with pytest.raises(ValueError, match="ends before"):
        script.Window.from_dates(date(2026, 12, 22), date(2026, 9, 15))


def test_selection_keeps_only_locked_out_password_accounts(harness: Harness) -> None:
    """Everybody verification is not holding back, or outside the window, is left alone."""
    wanted = harness.add()
    harness.add(email_verified=True)
    harness.add(disabled=True)
    harness.add(deleted=True)
    harness.add(is_service_account=True)
    harness.add(created_at="2026-12-23T00:00:00.000000Z")
    harness.add(password=False)
    harness.ses.suppressed[harness.add(email="Blocked@example.com").lower()] = "BOUNCE"
    harness.ses.suppressed["unrelated@example.com"] = "BOUNCE"
    harness.add(verification_resent_at=INSIDE)
    harness.logs.issued(str(harness.row(harness.add())["id"]))

    selection = harness.select()

    assert [candidate.email for candidate in selection.pending] == [wanted]
    assert selection.scanned == 10
    assert selection.unverified == 5
    assert selection.other_sign_in == 1
    assert selection.suppressed == 1
    assert selection.already_sent == 1
    assert selection.has_working_link == 1


def test_logs_that_cannot_be_read_stop_the_selection(harness: Harness) -> None:
    """An unreadable or missing log is never taken to mean nobody was sent a link."""
    harness.add()
    harness.logs.errors[API_GROUP] = client_error("AccessDeniedException", 400)
    with pytest.raises(script.LogsUnavailableError, match="AccessDeniedException"):
        harness.select()

    harness.logs.errors.clear()
    harness.logs.messages[API_GROUP] = []
    with pytest.raises(script.LogsUnavailableError, match="hold nothing"):
        harness.select()

    del harness.logs.messages[API_GROUP]
    with pytest.raises(script.LogsUnavailableError, match="does not exist"):
        harness.select()


def test_logs_that_do_not_reach_back_stop_the_selection(harness: Harness) -> None:
    """Expired or younger logs stop the run; unexpired or unlimited ones do not."""
    harness.add()
    harness.logs.retention = 1
    with pytest.raises(script.LogsUnavailableError, match="do not reach back"):
        harness.select()
    harness.logs.retention = 7
    harness.logs.created = SINCE + timedelta(seconds=1)
    with pytest.raises(script.LogsUnavailableError, match="do not reach back"):
        harness.select()

    harness.logs.created = SINCE
    harness.logs.retention = None
    assert len(harness.select().pending) == 1


def test_a_link_event_without_a_user_stops_the_selection(harness: Harness) -> None:
    """A changed log format cannot quietly hide who has a link."""
    harness.logs.messages[API_GROUP].append(json.dumps({"event": script.LINK_ISSUED_EVENT}))

    with pytest.raises(script.LogsUnavailableError, match="names no user"):
        harness.select()


def test_rate_is_capped_and_batches_wait_for_feedback(harness: Harness) -> None:
    """Sends are spaced by the rate, and the first message and the run's end wait to settle."""
    for _ in range(5):
        harness.add()

    outcome = harness.send(per_minute=6, settle_seconds=90)

    assert outcome.sent == 5
    assert harness.sleeps == [90, 10, 10, 10, 90]


def test_a_batch_wait_never_beats_the_rate(harness: Harness) -> None:
    """A one-a-minute rate holds even with the shortest settle time."""
    harness.add()
    harness.add()

    harness.send(per_minute=1, settle_seconds=60)

    assert harness.sleeps[0] == 60


@pytest.mark.parametrize(
    "limits",
    [
        {"per_minute": 0},
        {"per_minute": script.MAX_PER_MINUTE + 1},
        {"first_batch": 0},
        {"first_batch": script.MAX_FIRST_BATCH + 1},
        {"batch_size": 0},
        {"batch_size": script.MAX_BATCH_SIZE + 1},
        {"settle_seconds": 0},
        {"first_batch_bounces": 0},
        {"min_bounces": 0},
        {"bounce_rate": 1},
        {"max_complaints": -1},
    ],
)
def test_limits_outside_their_range_are_refused(limits: dict[str, Any]) -> None:
    """The caps hold whatever the command line asks for."""
    with pytest.raises(ValueError, match="must be"):
        script.Limits(**limits)


@pytest.mark.parametrize(
    ("mailed", "bounced", "stops"),
    [
        (10, 1, False),
        (10, 2, True),
        (3, 2, True),
        (11, 1, False),
        (35, 2, True),
        (39, 2, True),
        (40, 2, False),
        (60, 3, False),
        (59, 3, True),
        (110, 5, False),
        (110, 6, True),
    ],
)
def test_bounce_rule(mailed: int, bounced: int, stops: bool) -> None:
    """Two bounces stop the first ten; after that it takes two and more than five percent."""
    tally = script.Tally(mailed=mailed, delivered=0, bounced=bounced, complained=0, confirmed=0)

    assert bool(script.Limits().breach(tally)) is stops


def test_a_tenth_bouncing_goes_on_to_the_second_batch(harness: Harness) -> None:
    """One bounce in the first ten lets the next run send."""
    for _ in range(12):
        harness.add()
    harness.outcomes = {3: "Bounce"}

    first, second = harness.send(), harness.send()

    assert (first.sent, first.stopped) == (10, "")
    assert (second.sent, second.stopped) == (2, "")
    assert harness.tally() == script.Tally(mailed=12, delivered=11, bounced=1, complained=0, confirmed=0)


def test_two_bounces_stop_the_run_until_the_limits_change(harness: Harness) -> None:
    """The stop outlives the run, and only a rerun with other limits goes on."""
    for _ in range(12):
        harness.add()
    harness.outcomes = {3: "Bounce", 4: "Reject"}

    first = harness.send()
    second = harness.send()
    third = harness.send(first_batch_bounces=3, min_bounces=3)

    assert (first.sent, first.stopped) == (10, "bounces: 2 of 10 mailed")
    assert (second.sent, second.stopped) == (0, "bounces: 2 of 10 mailed")
    assert (third.sent, third.stopped) == (2, "")


def test_a_run_sends_one_batch_sized_by_who_is_already_marked(harness: Harness) -> None:
    """Ten when nobody is marked, then twenty-five a run, however many are pending."""
    for _ in range(40):
        harness.add()

    runs = [harness.send() for _ in range(4)]

    assert [run.sent for run in runs] == [10, 25, 5, 0]
    assert [run.stopped for run in runs] == [""] * 4
    assert len(set(harness.ses.sent)) == 40


def test_one_marked_user_is_enough_for_the_larger_batch() -> None:
    """The size depends only on whether the table holds a marker."""
    assert [script.Limits().batch_for(mailed) for mailed in (0, 1, 10, 100)] == [10, 25, 25, 25]


def test_one_silent_message_holds_the_next_batch(harness: Harness) -> None:
    """Every message id of the earlier sends needs an event, and a late one lets the run go on."""
    for _ in range(12):
        harness.add()
    harness.outcomes = {5: ""}
    assert harness.send().sent == 10
    harness.elapsed = timedelta(days=2)

    held = harness.send()
    harness.logs.messages[OUTCOME_GROUP].append(f"Delivery m-5 {CONFIGURATION_SET}")
    resumed = harness.send()

    assert (held.sent, held.stopped) == (0, "the results of 1 earlier sends cannot be read yet")
    assert (resumed.sent, resumed.stopped) == (2, "")


def test_the_next_batch_waits_for_the_settle_time(harness: Harness) -> None:
    """A delivery can still turn into a bounce or complaint just after the last send."""
    harness.add()
    harness.send()
    harness.add()
    harness.elapsed = timedelta(seconds=-60)

    held = harness.send()
    harness.elapsed = timedelta()
    resumed = harness.send()

    assert (held.sent, "cannot be read yet" in held.stopped) == (0, True)
    assert resumed.sent == 1


def test_a_send_with_no_message_id_holds_the_next_batch_for_a_day(harness: Harness) -> None:
    """Its event can never be matched, so only time lets the suppression list answer for it."""
    harness.add()
    harness.ses.failures = [ReadTimeoutError(endpoint_url="https://ses")]
    harness.send()
    harness.add()

    harness.elapsed = timedelta(hours=23, minutes=59)
    held = harness.send()
    harness.elapsed = timedelta(hours=24)
    resumed = harness.send()

    assert (held.sent, "cannot be read yet" in held.stopped) == (0, True)
    assert (resumed.sent, resumed.stopped) == (1, "")


def test_nothing_is_sent_once_the_campaign_ends_mid_run(harness: Harness) -> None:
    """The end is checked before every send, not only when the run starts."""
    for _ in range(5):
        harness.add()
    harness.elapsed = script.CAMPAIGN_ENDS - NOW - timedelta(seconds=125)

    outcome = harness.send()

    assert (outcome.sent, outcome.stopped) == (2, "the campaign has ended")


@pytest.mark.parametrize(
    ("since", "ends"),
    [
        (None, script.CAMPAIGN_ENDS),
        (script.CAMPAIGN_ENDS, script.CAMPAIGN_ENDS),
        (datetime(2026, 12, 27, 20, 58, 50, tzinfo=UTC), datetime(2027, 1, 3, 20, 58, tzinfo=UTC)),
        (datetime(2026, 12, 25, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    ],
)
def test_the_stricter_end_wins(since: datetime | None, ends: datetime) -> None:
    """The fixed end cannot be moved out, only brought in by an earlier start of working mail."""
    assert script.deadline(since) == ends


def test_a_suppressed_address_counts_once_with_its_event(harness: Harness) -> None:
    """The suppression list catches what the log missed, without counting anybody twice."""
    first, second = harness.add(), harness.add()
    harness.outcomes = {1: "Bounce"}
    harness.send()
    harness.ses.suppressed = {first.lower(): "BOUNCE", second.lower(): "COMPLAINT", "other@example.com": "BOUNCE"}

    tally = harness.tally()

    assert (tally.bounced, tally.complained) == (1, 1)


def test_one_complaint_stops_the_run(harness: Harness) -> None:
    """Any complaint is one too many."""
    for _ in range(12):
        harness.add()
    harness.outcomes = {3: "Complaint"}

    outcome = harness.send()

    assert (outcome.sent, outcome.stopped) == (10, "complaints: 1 of 10 mailed")


def test_a_batch_with_no_outcome_stops_the_run(harness: Harness) -> None:
    """Silence means the outcome log is broken, not that nothing bounced."""
    for _ in range(12):
        harness.add()
    harness.outcomes = dict.fromkeys(range(2, 11), "")

    outcome = harness.send()

    assert outcome.sent == 10
    assert "no outcome" in outcome.stopped


@pytest.mark.parametrize("reported_set", ["carmodpicker-simulator", ""])
def test_the_first_message_must_show_the_expected_configuration_set(harness: Harness, reported_set: str) -> None:
    """The set is read from the SES event, so a wrong or missing one stops after one message."""
    for _ in range(3):
        harness.add()
    harness.reported_set = reported_set

    outcome = harness.send()

    assert outcome.sent == len(harness.ses.sent) == 1
    assert "configuration set" in outcome.stopped


def test_a_silent_first_message_stops_the_run(harness: Harness) -> None:
    """Nothing more is sent until SES has reported on the first message."""
    harness.add()
    harness.add()
    harness.outcomes = {1: ""}

    outcome = harness.send()

    assert outcome.sent == len(harness.ses.sent) == 1
    assert "no outcome" in outcome.stopped


def test_an_unconfirmed_first_message_stops_the_run(harness: Harness) -> None:
    """Without a message id there is no event to check, so no second message goes out."""
    harness.add()
    harness.add()
    harness.ses.failures = [ReadTimeoutError(endpoint_url="https://ses")]

    outcome = harness.send()

    assert (outcome.sent, outcome.unconfirmed) == (0, 1)
    assert "first message" in outcome.stopped


def test_unusable_feedback_sends_nothing(harness: Harness) -> None:
    """A paused account, a blind suppression list or an unreadable one stops before sending."""
    harness.add()

    harness.ses.status = "SHUTDOWN"
    assert "paused" in harness.send().stopped
    harness.ses.status = "HEALTHY"
    harness.ses.reasons = ["BOUNCE"]
    assert "does not record" in harness.send().stopped
    harness.ses.reasons = ["BOUNCE", "COMPLAINT"]

    selection = harness.select()
    harness.logs.errors[OUTCOME_GROUP] = client_error("ResourceNotFoundException", 400)
    assert "ResourceNotFoundException" in harness.campaign(selection).run(selection.pending).stopped
    harness.logs.errors.clear()
    harness.ses.list_error = client_error("TooManyRequestsException", 429)
    assert "TooManyRequestsException" in harness.campaign(selection).run(selection.pending).stopped
    assert harness.ses.sent == []


def test_rerun_skips_everybody_already_mailed(harness: Harness) -> None:
    """The ledger is on the row, so only a new account is mailed the second time."""
    harness.add()
    harness.add()
    first = harness.send()
    late = harness.add()

    second = harness.send()

    assert first.sent == 2
    assert second.sent == 1
    assert harness.ses.sent[-1] == late
    assert len(set(harness.ses.sent)) == 3


@pytest.mark.parametrize(
    "change", [{"email_verified": True}, {"email": "moved@example.com"}, {"verification_resent_at": INSIDE}]
)
def test_a_user_who_changed_after_selection_is_not_mailed(harness: Harness, change: dict[str, Any]) -> None:
    """The claim rechecks the row, so a user who verified or was mailed meanwhile is skipped."""
    email = harness.add()
    candidate = harness.select().pending[0]
    harness.users.put(harness.row(email) | change)

    assert script.claim(harness.users, candidate, now=datetime.now(UTC)) is False


def test_a_refused_send_is_retried_and_an_unknown_one_is_not(harness: Harness) -> None:
    """Only a definite refusal releases the claim, and no message text is kept."""
    harness.add()
    harness.add()
    harness.ses.failures = [client_error("MessageRejected", 400), ReadTimeoutError(endpoint_url="https://ses")]

    first = harness.send()
    harness.elapsed = script.UNRECORDED_WAIT
    second = harness.send()

    assert (first.refused, first.unconfirmed, first.sent) == (1, 1, 0)
    assert first.error_codes == {"MessageRejected": 1, "ReadTimeoutError": 1}
    assert second.sent == 1


@pytest.mark.parametrize("code", sorted(script.REFUSAL_CODES))
def test_each_documented_refusal_releases_the_claim(harness: Harness, code: str) -> None:
    """SES says with these that it took nothing, so the user is still owed the email."""
    email = harness.add()
    harness.ses.failures = [client_error(code, 400)]

    assert harness.send().refused == 1
    assert script.LEDGER_FIELD not in harness.row(email)


@pytest.mark.parametrize(
    "failure",
    [
        client_error("InternalFailure", 500),
        client_error("MessageRejected", 500),
        client_error("RequestTimeout", 408),
        client_error("RequestTimeoutException", 400),
        client_error("SomethingNew", 400),
        ReadTimeoutError(endpoint_url="https://ses"),
        ConnectionClosedError(endpoint_url="https://ses"),
    ],
)
def test_any_other_answer_counts_as_unknown(harness: Harness, failure: Exception) -> None:
    """SES may have taken the message, so the claim stays."""
    email = harness.add()
    harness.ses.failures = [failure]

    assert harness.send().unconfirmed == 1
    assert script.LEDGER_FIELD in harness.row(email)


def test_an_answer_without_a_message_id_counts_as_unknown(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """There is no event to match, so the run stops with the user still marked."""
    email = harness.add()
    harness.add()
    monkeypatch.setattr(harness.ses, "send_email", lambda **_: {})

    outcome = harness.send()

    assert (outcome.sent, outcome.unconfirmed) == (0, 1)
    assert "first message" in outcome.stopped
    assert sum(script.LEDGER_FIELD in row for row in harness.users.iter_scan()) == 1
    assert script.MESSAGE_FIELD not in harness.row(email)


def test_the_claim_is_stored_before_ses_is_called(harness: Harness) -> None:
    """The marker is already on the row when SES takes the message, and is all that is added."""
    email = harness.add()
    before = harness.row(email)
    during: list[dict[str, Any]] = []
    harness.ses.on_send = lambda address: during.append(harness.row(address))

    harness.send()

    assert set(during[0]) - set(before) == {script.LEDGER_FIELD}
    after = harness.row(email)
    assert set(after) - set(before) == {script.LEDGER_FIELD, script.MESSAGE_FIELD}
    assert {name: after[name] for name in before} == before


class Crash(BaseException):
    """The process dying, which no handler in the script may tidy up after."""


@pytest.mark.parametrize(
    ("point", "marked", "mails"),
    [
        ("before the claim", False, 1),
        ("after the claim", True, 0),
        ("after SES accepts", True, 1),
        ("recording the message id", True, 1),
        ("after the message id is recorded", True, 1),
        ("releasing a refused claim", True, 0),
    ],
)
def test_no_crash_leads_to_a_second_email(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, point: str, marked: bool, mails: int
) -> None:
    """Wherever a run dies, later runs mail that person at most once in all."""
    email = harness.add()

    def crash(*_args: Any, **_kwargs: Any) -> None:
        """Die here."""
        raise Crash

    def crash_after(name: str) -> Callable[..., None]:
        """A script function that does its work and then dies."""
        real = getattr(script, name)

        def wrapped(*args: Any, **kwargs: Any) -> None:
            """Do the work, then die."""
            real(*args, **kwargs)
            raise Crash

        return wrapped

    report_outcome = harness.ses.on_send
    with monkeypatch.context() as patch:
        if point == "before the claim":
            patch.setattr(script, "claim", crash)
        elif point == "after the claim":
            patch.setattr(script, "claim", crash_after("claim"))
        elif point == "after SES accepts":
            harness.ses.on_send = crash
        elif point == "recording the message id":
            patch.setattr(script, "record_message", crash)
        elif point == "after the message id is recorded":
            patch.setattr(script, "record_message", crash_after("record_message"))
        else:
            harness.ses.failures = [client_error("MessageRejected", 400)]
            patch.setattr(script, "release", crash)
        with pytest.raises(Crash):
            harness.send()
    harness.ses.on_send = report_outcome
    assert (script.LEDGER_FIELD in harness.row(email)) is marked

    harness.elapsed = timedelta(days=2)
    harness.add()
    later = harness.send()

    assert later.stopped == ""
    assert harness.ses.sent.count(email) == mails


def test_a_release_leaves_another_claim_alone(harness: Harness) -> None:
    """Only the claim this run wrote, with no message id beside it, can be removed."""
    email = harness.add()
    candidate = harness.select().pending[0]
    assert script.claim(harness.users, candidate, now=NOW)

    script.release(harness.users, candidate, claimed_at=NOW - timedelta(seconds=1))
    assert script.LEDGER_FIELD in harness.row(email)
    script.record_message(harness.users, candidate, "m-1")
    script.release(harness.users, candidate, claimed_at=NOW)
    assert script.LEDGER_FIELD in harness.row(email)


def test_three_failures_in_a_row_stop_the_run(harness: Harness) -> None:
    """A sandboxed or misconfigured account fails fast instead of working down the list."""
    for _ in range(5):
        harness.add()
    harness.ses.failures = [client_error("MessageRejected", 400) for _ in range(5)]

    outcome = harness.send()

    assert outcome.refused == 3
    assert "in a row" in outcome.stopped


def test_only_the_mailed_link_verifies_the_account(harness: Harness) -> None:
    """Sending leaves the account unverified; the package's own confirm flow verifies it."""
    email = harness.add()
    harness.send()
    assert harness.row(email)["email_verified"] is False

    match = TOKEN.search(harness.ses.bodies[0])
    assert match is not None
    flows = IdentityFlows(
        harness.settings,
        CarModPickerIdentityHooks(UserRepository()),
        harness.stores,
        cast("TokenService", None),
        email_sender=RecordingEmailSender(),
    )
    flows.confirm_verification(match.group(1))

    row = harness.row(email)
    assert row["email_verified"] is True
    assert row[script.LEDGER_FIELD]
    assert row[script.MESSAGE_FIELD] == "m-1"
    assert harness.tally().confirmed == 1


def test_email_is_the_approved_text() -> None:
    """The words are the ones approved on CAR-184, with staging's own link in them."""
    settings, prefix = script.build_settings("staging")
    link = LinkService(settings, InMemoryIdentityTokenStore()).issue("user", "verify_email").url

    message = script.render(settings, to="a@example.com", link=link)

    assert prefix == "carmodpicker-staging"
    assert settings.email_from == "no-reply@staging.carmodpicker.com"
    assert link.startswith("https://staging.carmodpicker.com/verify-email?token=")
    assert link in message.html.replace("&amp;", "&")
    words = " ".join(message.text.replace(f" ({link})", "").split())
    assert (
        "You signed up for CarModPicker, but a problem on our side meant your confirmation email never arrived."
        " Sorry about that. Use this link to confirm your address and finish signing up. If you didn't sign up, you"
        " can ignore this email and we won't contact you again about it."
    ) in words


def test_settings_ignore_local_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own frontend or table prefix cannot leak into a deployed run."""
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:4000")
    monkeypatch.setenv("DYNAMODB_TABLE_PREFIX", "carmodpicker-local")

    settings, prefix = script.build_settings("production")

    assert settings.frontend_base_url == "https://carmodpicker.com"
    assert prefix == "carmodpicker-production"


ARGS = ["--environment", "staging", "--created-from", "2026-09-15", "--created-through", "2026-12-22"]
ARGS += ["--mail-working-since", SINCE.isoformat()]


@pytest.fixture
def cli(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Harness:
    """The harness with `main` pointed at its tables and SES account."""
    import boto3

    settings = harness.settings
    monkeypatch.setattr(script, "build_settings", lambda environment: (settings, PREFIX))
    monkeypatch.setattr(boto3, "client", lambda name, **kwargs: harness.logs if name == "logs" else harness.ses)
    monkeypatch.setattr(script.time, "sleep", harness.sleeps.append)
    monkeypatch.setattr(script, "utc_now", harness.now)
    return harness


def test_dry_run_is_the_default_and_prints_counts_only(
    cli: Harness, capsys: pytest.CaptureFixture[str], aws_operations: RecordedOperations
) -> None:
    """Without --send nothing is written or sent, and no address or id is printed."""
    email = cli.add()
    aws_operations.clear()

    status = script.main([*ARGS, "--region", REGION])

    printed = capsys.readouterr()
    assert status == 0
    assert "pending: 1" in printed.out
    assert "@" not in printed.out + printed.err
    assert email.partition("@")[0] not in printed.out + printed.err
    assert aws_operations.writes() == []
    assert cli.ses.sent == []


def test_send_refuses_an_unexpected_count(cli: Harness, capsys: pytest.CaptureFixture[str]) -> None:
    """The count must match the dry run's, so a wrong window sends nothing."""
    cli.add()

    assert script.main([*ARGS, "--region", REGION, "--send", "--expect", "2"]) == 1
    assert "REFUSED" in capsys.readouterr().err
    assert cli.ses.sent == []


@pytest.mark.parametrize(
    "mode", [["--alert-test"], ARGS[2:], [*ARGS[2:], "--send", "--expect", "1"]], ids=["alert-test", "dry-run", "send"]
)
def test_the_script_refuses_to_run_after_the_campaign(
    cli: Harness, capsys: pytest.CaptureFixture[str], aws_operations: RecordedOperations, mode: list[str]
) -> None:
    """Every mode but the report stops at the end, before reading or sending anything."""
    cli.add()
    cli.elapsed = script.CAMPAIGN_ENDS - NOW
    aws_operations.clear()

    assert script.main(["--environment", "staging", "--region", REGION, *mode]) == 1
    assert "REFUSED: the campaign ended at" in capsys.readouterr().err
    assert (cli.ses.sent, aws_operations.calls) == ([], [])
    assert script.main(["--environment", "staging", "--region", REGION, "--report"]) == 0


def test_an_earlier_start_of_working_mail_ends_the_campaign_sooner(
    cli: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """Past the API log retention nobody can tell who already has a working link."""
    cli.add()
    late = [*ARGS[:-1], (NOW - timedelta(days=7)).isoformat()]

    assert script.main([*late, "--region", REGION, "--send", "--expect", "1"]) == 1
    assert "ended at 2026-12-29T12:00:00Z" in capsys.readouterr().err
    assert cli.ses.sent == []


@pytest.mark.parametrize(
    "option",
    [
        "--per-minute",
        "--first-batch",
        "--batch-size",
        "--settle-seconds",
        "--first-batch-bounces",
        "--min-bounces",
        "--bounce-rate",
        "--max-complaints",
    ],
)
def test_no_option_changes_a_limit(option: str) -> None:
    """The batch sizes and stop rules change only with a reviewed change to the script."""
    with pytest.raises(SystemExit):
        script.parse_args([*ARGS, option, "1"])


def test_send_needs_an_expected_count() -> None:
    """--send alone is a usage error."""
    with pytest.raises(SystemExit):
        script.parse_args([*ARGS, "--send"])


def test_send_mails_the_pending_users_without_naming_them(cli: Harness, capsys: pytest.CaptureFixture[str]) -> None:
    """A confirmed run sends and reports counts and codes, never an address."""
    cli.add()
    cli.add()
    cli.ses.failures = [client_error("MessageRejected", 400)]

    status = script.main([*ARGS, "--region", REGION, "--send", "--expect", "2"])

    printed = capsys.readouterr()
    assert status == 1
    assert "sent: 1" in printed.out
    assert "MessageRejected: 1" in printed.err
    assert "@" not in printed.out + printed.err


@pytest.mark.parametrize(("count", "status"), [(120, 0), (121, 1)])
def test_more_than_the_approved_count_is_refused(
    cli: Harness, monkeypatch: pytest.MonkeyPatch, count: int, status: int
) -> None:
    """A dry run above the ceiling fails, so nobody can take its count to --send."""
    pending = [script.Candidate(user_id=str(number), email="a@example.com") for number in range(count)]
    monkeypatch.setattr(script, "select", lambda *args, **kwargs: script.Selection(pending=pending))

    assert script.main([*ARGS, "--region", REGION]) == status


def test_send_above_the_approved_count_sends_nothing(cli: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """A matching --expect does not lift the ceiling."""
    cli.add()
    monkeypatch.setattr(script, "MAX_PENDING", 0)

    assert script.main([*ARGS, "--region", REGION, "--send", "--expect", "1"]) == 1
    assert cli.ses.sent == []


def test_unreadable_logs_end_the_command_without_sending(cli: Harness, capsys: pytest.CaptureFixture[str]) -> None:
    """The command says why it stopped and names nobody."""
    cli.add()
    cli.logs.errors[API_GROUP] = client_error("AccessDeniedException", 400)

    status = script.main([*ARGS, "--region", REGION, "--send", "--expect", "1"])

    printed = capsys.readouterr()
    assert status == 1
    assert "STOPPED" in printed.err
    assert "@" not in printed.out + printed.err
    assert cli.ses.sent == []


def test_report_prints_counts_and_writes_nothing(
    cli: Harness, capsys: pytest.CaptureFixture[str], aws_operations: RecordedOperations
) -> None:
    """The report covers earlier runs and needs no window."""
    cli.add()
    cli.add()
    cli.outcomes = {1: "Bounce"}
    cli.send()
    aws_operations.clear()

    status = script.main(["--environment", "staging", "--region", REGION, "--report"])

    printed = capsys.readouterr().out
    assert status == 0
    for line in ("mailed: 2", "delivered: 1", "bounced: 1", "complained: 0", "confirmed: 0", "not readable yet: 0"):
        assert line in printed
    assert "@" not in printed
    assert aws_operations.writes() == []


@pytest.mark.parametrize(
    "extra",
    [
        ["--report", "--send"],
        ["--alert-test", "--send"],
        ["--alert-test", "--report"],
        [],
        ["--mail-working-since", "2026-12-27T20:58:50"],
        ["--created-from", "x"],
    ],
)
def test_incomplete_command_lines_are_refused(extra: list[str]) -> None:
    """A missing window or start time, or a time without an offset, is a usage error."""
    with pytest.raises(SystemExit):
        script.parse_args(["--environment", "staging", *extra])


def test_alert_test_sends_one_simulated_bounce_and_touches_no_user(
    cli: Harness, capsys: pytest.CaptureFixture[str], aws_operations: RecordedOperations
) -> None:
    """The alert test mails only the simulator, through the transactional configuration set."""
    cli.add()
    aws_operations.clear()

    status = script.main(["--environment", "staging", "--region", REGION, "--alert-test"])

    printed = capsys.readouterr()
    assert status == 0
    assert cli.ses.sent == ["bounce@simulator.amazonses.com"]
    assert cli.ses.configuration_sets == [CONFIGURATION_SET]
    assert "simulated bounces sent: 1" in printed.out
    assert "@" not in printed.out + printed.err
    assert aws_operations.calls == []


def test_a_refused_alert_test_fails_with_only_the_code(cli: Harness, capsys: pytest.CaptureFixture[str]) -> None:
    """SES's message can quote an address, so only its code is printed."""
    cli.ses.failures = [client_error("AccessDeniedException", 403)]

    status = script.main(["--environment", "staging", "--region", REGION, "--alert-test"])

    printed = capsys.readouterr()
    assert status == 1
    assert "AccessDeniedException" in printed.err
    assert "@" not in printed.out + printed.err
    assert cli.ses.sent == []


@pytest.mark.parametrize("mode", [["--alert-test"], [*ARGS[2:], "--send", "--expect", "1"]])
def test_mail_goes_through_a_client_that_never_retries(
    cli: Harness, monkeypatch: pytest.MonkeyPatch, mode: list[str]
) -> None:
    """A retry after a timeout could mail the same person twice."""
    import boto3

    cli.add()
    retrying = FakeSes(failures=[AssertionError("sent through a client that retries")])

    def client(name: str, **kwargs: Any) -> FakeSes | FakeLogs:
        """The mailing account only for a single-attempt client."""
        if name == "logs":
            return cli.logs
        config = kwargs.get("config")
        return cli.ses if config is not None and config.retries == {"total_max_attempts": 1} else retrying

    monkeypatch.setattr(boto3, "client", client)

    assert script.main(["--environment", "staging", "--region", REGION, *mode]) == 0
    assert len(cli.ses.sent) == 1
    assert retrying.sent == []


def test_send_calls_only_what_the_campaign_role_allows(cli: Harness, aws_operations: RecordedOperations) -> None:
    """A new DynamoDB call needs a matching grant in `iam_verification_campaign.tf`.

    `DescribeTable` is left out because only `webbpulse.testing` makes it, to check a
    write's keys against the moto table.
    """
    cli.add()
    aws_operations.clear()

    assert script.main([*ARGS, "--region", REGION, "--send", "--expect", "1"]) == 0
    assert set(aws_operations.calls) - {("dynamodb", "DescribeTable")} == {
        ("dynamodb", "Scan"),
        ("dynamodb", "GetItem"),
        ("dynamodb", "UpdateItem"),
        ("dynamodb", "PutItem"),
    }


def test_an_unexpected_error_prints_only_its_type(
    cli: Harness, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An error's message may quote an address or a link, so it is never printed."""
    address = cli.add()

    def explode(*_args: Any, **_kwargs: Any) -> None:
        """Fail the way a rendering bug would."""
        raise ValueError(address)

    monkeypatch.setattr(script, "render", explode)

    status = script.main([*ARGS, "--region", REGION, "--send", "--expect", "1"])

    printed = capsys.readouterr()
    assert status == 1
    assert "STOPPED: unexpected ValueError" in printed.err
    assert "Traceback" not in printed.err
    assert "@" not in printed.out + printed.err
    assert script.LEDGER_FIELD not in cli.row(address)
