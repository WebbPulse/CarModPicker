"""`scripts/resend_verification_emails.py` against moto tables and a fake SES account."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, cast

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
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
        failures: Exceptions the next sends raise, in order.
        on_send: Called with each accepted recipient.
        list_error: Raised by every suppression list read when set.
    """

    suppressed: dict[str, str] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=lambda: ["BOUNCE", "COMPLAINT"])
    status: str = "HEALTHY"
    sent: list[str] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)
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
class Harness:
    """The script's collaborators over moto, with recorded sleeps.

    Attributes:
        users: The users table through the package repository.
        stores: The identity stores.
        settings: The identity settings.
        ses: The fake SES account.
        sleeps: Every wait the run asked for.
    """

    users: Repository
    stores: IdentityStores
    settings: IdentitySettings
    ses: FakeSes = field(default_factory=FakeSes)
    sleeps: list[float] = field(default_factory=list)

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
    def feedback(self) -> script.SuppressionFeedback:
        """The feedback reader over the fake account."""
        return script.SuppressionFeedback(cast("SESV2Client", self.ses))

    def select(self) -> script.Selection:
        """Run the selection over the default window.

        Returns:
            The selection.
        """
        assert self.stores.credentials is not None
        return script.select(self.users, self.stores.credentials, WINDOW, self.feedback.suppressed())

    def send(self, **limits: Any) -> script.Outcome:
        """Select and send, with fast limits unless overridden.

        Args:
            **limits: Overrides for `Limits`.

        Returns:
            The run's outcome.
        """
        assert self.stores.identity_tokens is not None
        selection = self.select()
        campaign = script.Campaign(
            users=self.users,
            links=LinkService(self.settings, self.stores.identity_tokens),
            settings=self.settings,
            sender=SesV2EmailSender.from_settings(self.settings, self.ses),
            feedback=self.feedback,
            limits=script.Limits(**limits),
            sleep=self.sleeps.append,
        )
        return campaign.run(selection.pending, selection.mailed)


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

    selection = harness.select()

    assert [candidate.email for candidate in selection.pending] == [wanted]
    assert selection.scanned == 9
    assert selection.unverified == 4
    assert selection.without_password == 1
    assert selection.suppressed == 1
    assert selection.already_sent == 1


def test_rate_is_capped_and_batches_wait_for_feedback(harness: Harness) -> None:
    """Sends are spaced by the rate, and each batch and the run's end wait to settle."""
    for _ in range(5):
        harness.add()

    outcome = harness.send(per_minute=6, batch_size=2, settle_seconds=90)

    assert outcome.sent == 5
    assert harness.sleeps == [10, 90, 10, 90, 90]


def test_a_batch_wait_never_beats_the_rate(harness: Harness) -> None:
    """A one-a-minute rate holds even with the shortest settle time and batches of one."""
    harness.add()
    harness.add()

    harness.send(per_minute=1, batch_size=1, settle_seconds=60)

    assert harness.sleeps[0] == 60


@pytest.mark.parametrize(
    "limits",
    [
        {"per_minute": 0},
        {"per_minute": script.MAX_PER_MINUTE + 1},
        {"batch_size": 0},
        {"batch_size": script.MAX_BATCH_SIZE + 1},
        {"settle_seconds": 0},
        {"bounce_rate": 0.06},
        {"complaint_rate": 0.01},
    ],
)
def test_limits_cannot_be_loosened_past_the_caps(limits: dict[str, Any]) -> None:
    """The caps hold whatever the command line asks for."""
    with pytest.raises(ValueError, match="must be"):
        script.Limits(**limits)


def test_bounces_stop_the_run_and_keep_it_stopped(harness: Harness) -> None:
    """Two bounces in the first batch stop the second, and a re-run sends nothing."""
    for _ in range(8):
        harness.add()

    def bounce_first_two(address: str) -> None:
        """Suppress the first two recipients, as SES does after a hard bounce."""
        if len(harness.ses.sent) <= 2:
            harness.ses.suppressed[address] = "BOUNCE"

    harness.ses.on_send = bounce_first_two

    first = harness.send(batch_size=4)
    second = harness.send(batch_size=4)

    assert first.sent == 4
    assert "bounce rate" in first.stopped
    assert second.sent == 0
    assert "bounce rate" in second.stopped
    assert len(harness.ses.sent) == 4


def test_one_early_bounce_does_not_stop_the_run(harness: Harness) -> None:
    """A single bounce in a small batch is under the floor's five percent."""
    for _ in range(4):
        harness.add()
    harness.ses.on_send = lambda address: harness.ses.suppressed.setdefault(harness.ses.sent[0], "BOUNCE")

    outcome = harness.send(batch_size=2)

    assert outcome.sent == 4
    assert outcome.stopped == ""


def test_one_complaint_stops_the_run(harness: Harness) -> None:
    """At this campaign's size any complaint is over a tenth of a percent."""
    for _ in range(4):
        harness.add()
    harness.ses.on_send = lambda address: harness.ses.suppressed.setdefault(harness.ses.sent[0], "COMPLAINT")

    outcome = harness.send(batch_size=2)

    assert outcome.sent == 2
    assert "complaint rate" in outcome.stopped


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
    harness.ses.list_error = client_error("TooManyRequestsException", 429)
    assert harness.stores.identity_tokens is not None
    campaign = script.Campaign(
        users=harness.users,
        links=LinkService(harness.settings, harness.stores.identity_tokens),
        settings=harness.settings,
        sender=SesV2EmailSender.from_settings(harness.settings, harness.ses),
        feedback=harness.feedback,
        limits=script.Limits(),
        sleep=harness.sleeps.append,
    )
    assert "TooManyRequestsException" in campaign.run(selection.pending, selection.mailed).stopped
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
    second = harness.send()

    assert (first.refused, first.unconfirmed, first.sent) == (1, 1, 0)
    assert first.error_codes == {"MessageRejected": 1, "ReadTimeoutError": 1}
    assert second.sent == 1


def test_a_server_error_counts_as_unknown(harness: Harness) -> None:
    """SES may have taken a message it answered with a 500, so the claim stays."""
    email = harness.add()
    harness.ses.failures = [client_error("InternalFailure", 500)]

    assert harness.send().unconfirmed == 1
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

    assert harness.row(email)["email_verified"] is True


def test_email_points_at_its_own_environment() -> None:
    """The one message carries the link, its lifetime and staging's own reset page."""
    settings, prefix = script.build_settings("staging")
    link = LinkService(settings, InMemoryIdentityTokenStore()).issue("user", "verify_email").url

    message = script.render(settings, to="a@example.com", link=link, expiry="24 hours")

    assert prefix == "carmodpicker-staging"
    assert settings.email_from == "no-reply@staging.carmodpicker.com"
    assert link.startswith("https://staging.carmodpicker.com/verify-email?token=")
    assert link in message.text
    assert "expires in 24 hours" in message.text
    assert "https://staging.carmodpicker.com/forgot-password" in message.text


def test_settings_ignore_local_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own frontend or table prefix cannot leak into a deployed run."""
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:4000")
    monkeypatch.setenv("DYNAMODB_TABLE_PREFIX", "carmodpicker-local")

    settings, prefix = script.build_settings("production")

    assert settings.frontend_base_url == "https://carmodpicker.com"
    assert prefix == "carmodpicker-production"


ARGS = ["--environment", "staging", "--created-from", "2026-09-15", "--created-through", "2026-12-22"]


@pytest.fixture
def cli(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Harness:
    """The harness with `main` pointed at its tables and SES account."""
    import boto3

    settings = harness.settings
    monkeypatch.setattr(script, "build_settings", lambda environment: (settings, PREFIX))
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: harness.ses)
    monkeypatch.setattr(script.time, "sleep", harness.sleeps.append)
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
