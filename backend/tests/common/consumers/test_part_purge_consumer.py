"""Covers the part purge cascade.

The parts stream producer, the queue drainer, idempotency under retry and bisect, and the same
cascade against real repositories.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from webbpulse.pagination import FullFetchReason

from app.domains.catalog.consumers.part_purge import (
    MESSAGE_KIND,
    MESSAGE_VERSION,
    group_records_by_part,
    handle_queue,
    handle_stream,
    is_queue_event,
    message_body,
    part_id_from_message,
    part_id_from_record,
    process_queue_records,
    process_stream_records,
    purge_related_rows,
)
from tests.common.consumers.delivered import as_delivered

QUEUE_URL = "https://sqs.us-west-2.amazonaws.com/123456789012/carmodpicker-test-part-purge"


def stream_record(
    part_id: str | None = None,
    sequence_number: str = "1",
    event_name: str = "MODIFY",
    deleted: bool = True,
    previously_deleted: bool = False,
    include_new_image: bool = True,
) -> dict[str, Any]:
    """One parts stream record in the low level wire shape an event source mapping delivers."""
    part_id = part_id or str(uuid4())
    new_image = {
        "id": {"S": part_id},
        "name": {"S": "A part"},
        "deleted": {"BOOL": deleted},
        "deleted_at": {"S": "2026-09-09T00:00:00Z"} if deleted else {"NULL": True},
    }
    old_image = {
        "id": {"S": part_id},
        "name": {"S": "A part"},
        "deleted": {"BOOL": previously_deleted},
    }

    dynamodb: dict[str, Any] = {
        "Keys": {"id": {"S": part_id}},
        "OldImage": old_image,
        "SequenceNumber": sequence_number,
        "StreamViewType": "NEW_AND_OLD_IMAGES",
    }
    if include_new_image:
        dynamodb["NewImage"] = new_image

    return {
        "eventID": sequence_number,
        "eventName": event_name,
        "eventSource": "aws:dynamodb",
        "sequenceNumber": sequence_number,
        "dynamodb": dynamodb,
    }


def queue_record(part_id: str | None = None, message_id: str = "m1") -> dict[str, Any]:
    """One SQS record in the shape an SQS event source mapping delivers."""
    return {
        "messageId": message_id,
        "receiptHandle": f"receipt-{message_id}",
        "body": message_body(UUID(part_id or str(uuid4()))),
        "eventSource": "aws:sqs",
        "awsRegion": "us-west-2",
    }


class FakeSqs:
    """Records what was sent, and can be told to fail for one part."""

    def __init__(self) -> None:
        """Start with nothing sent and no part configured to fail."""
        self.sent: list[dict[str, str]] = []
        self.fail_for: set[str] = set()

    def send_message(self, QueueUrl: str, MessageBody: str) -> dict[str, str]:  # noqa: N803
        """Record the send, or raise for a part marked as failing."""
        payload = json.loads(MessageBody)
        if payload["part_id"] in self.fail_for:
            msg = "SQS is unavailable"
            raise RuntimeError(msg)
        self.sent.append({"QueueUrl": QueueUrl, "MessageBody": MessageBody})
        return {"MessageId": "sent"}

    @property
    def sent_part_ids(self) -> list[str]:
        """The part ids carried by every message sent so far."""
        return [json.loads(entry["MessageBody"])["part_id"] for entry in self.sent]


class FakeDeleteForEntities:
    """A `votes` or `reports` repository: query-then-delete, counted."""

    def __init__(self, rows: dict[str, int]) -> None:
        """Start from a per part row count with no part configured to fail."""
        self.rows = dict(rows)
        self.calls: list[UUID] = []
        self.fail_for: set[str] = set()

    def delete_for_entities(self, entity_type: str, entity_ids: list[UUID]) -> int:
        """Remove and count the rows for each part, or raise for one marked as failing."""
        assert entity_type == "part"
        removed = 0
        for entity_id in entity_ids:
            self.calls.append(entity_id)
            if str(entity_id) in self.fail_for:
                msg = "DynamoDB throttled"
                raise RuntimeError(msg)
            removed += self.rows.pop(str(entity_id), 0)
        return removed


class FakeUsage:
    """A build list part usage row the cascade only needs an id from."""

    def __init__(self, usage_id: str) -> None:
        """Hold the usage row id."""
        self.id = usage_id


class FakeBuildListParts:
    """Query by index, then batch delete the ids found."""

    def __init__(self, rows: dict[str, list[str]]) -> None:
        """Start from a per part list of usage row ids."""
        self.rows = {key: list(value) for key, value in rows.items()}
        self.queries: list[UUID] = []
        self.deleted: list[list[str]] = []
        self.fail_for: set[str] = set()

    def query_all(self, index: str, key_value: Any, *, reason: FullFetchReason) -> list[FakeUsage]:
        """The usage rows off the part index, or raise for a part marked as failing."""
        assert index == "part_id-index"
        assert reason == "cleanup-sweep"
        self.queries.append(key_value)
        if str(key_value) in self.fail_for:
            msg = "DynamoDB throttled"
            raise RuntimeError(msg)
        return [FakeUsage(usage_id) for usage_id in self.rows.get(str(key_value), [])]

    def batch_delete(self, keys: list[str]) -> None:
        """Record and apply one batch delete of usage rows."""
        self.deleted.append(list(keys))
        for part_id, usage_ids in self.rows.items():
            self.rows[part_id] = [usage_id for usage_id in usage_ids if usage_id not in set(keys)]


class FakeAlerts:
    """A part_price_alerts repository deleted by part id, counted."""

    def __init__(self, rows: dict[str, int]) -> None:
        """Start from a per part alert count."""
        self.rows = dict(rows)
        self.calls: list[list[UUID]] = []
        self.fail_for: set[str] = set()

    def delete_for_parts(self, part_ids: list[UUID]) -> int:
        """Remove and count the alerts for each part, or raise for one marked as failing."""
        self.calls.append(list(part_ids))
        removed = 0
        for part_id in part_ids:
            if str(part_id) in self.fail_for:
                msg = "DynamoDB throttled"
                raise RuntimeError(msg)
            removed += self.rows.pop(str(part_id), 0)
        return removed


class FakeRepos:
    """A repository bundle covering the four tables the cascade touches."""

    def __init__(
        self,
        votes: FakeDeleteForEntities,
        reports: FakeDeleteForEntities,
        build_list_parts: FakeBuildListParts,
        part_price_alerts: FakeAlerts,
    ) -> None:
        """Wire the four per table fakes into one bundle."""
        self.votes = votes
        self.reports = reports
        self.build_list_parts = build_list_parts
        self.part_price_alerts = part_price_alerts

    def is_empty_for(self, part_id: str) -> bool:
        """Whether the cascade has removed everything referencing this part."""
        return (
            part_id not in self.votes.rows
            and part_id not in self.reports.rows
            and not self.build_list_parts.rows.get(part_id)
            and part_id not in self.part_price_alerts.rows
        )


def build_world(part_id: str) -> FakeRepos:
    """A part with one row in each of the four cascade tables."""
    return FakeRepos(
        votes=FakeDeleteForEntities({part_id: 3}),
        reports=FakeDeleteForEntities({part_id: 1}),
        build_list_parts=FakeBuildListParts({part_id: ["usage-a", "usage-b"]}),
        part_price_alerts=FakeAlerts({part_id: 2}),
    )


class TestRecordParsing:
    """Which parts stream records name a part whose cascade should run."""

    def test_a_tombstone_yields_its_part_id(self) -> None:
        """A fresh tombstone yields the part id to cascade."""
        part_id = str(uuid4())
        assert part_id_from_record(stream_record(part_id=part_id)) == UUID(part_id)

    def test_an_ordinary_edit_is_ignored(self) -> None:
        """The overwhelming majority of what this stream carries."""
        assert part_id_from_record(stream_record(deleted=False)) is None

    def test_an_already_tombstoned_row_is_ignored(self) -> None:
        """The cascade for it is already in flight or already done."""
        record = stream_record(deleted=True, previously_deleted=True)
        assert part_id_from_record(record) is None

    def test_a_remove_is_ignored(self) -> None:
        """The hard delete that follows a drained cascade must not re-enqueue it."""
        record = stream_record(event_name="REMOVE", include_new_image=False)
        assert part_id_from_record(record) is None

    @pytest.mark.parametrize(
        "falsy_flag",
        [{"N": "0"}, {"S": ""}, {"M": {}}, {"L": []}, {"NULL": True}],
        ids=["N-zero", "S-empty", "M-empty", "L-empty", "NULL"],
    )
    def test_a_falsy_deleted_of_any_type_is_not_a_tombstone(self, falsy_flag: dict[str, Any]) -> None:
        """A `deleted` flag decodes to its value whatever its type, so a falsy one never starts a cascade."""
        record = stream_record(deleted=False)
        record["dynamodb"]["NewImage"]["deleted"] = falsy_flag
        assert part_id_from_record(record) is None

    def test_map_list_and_set_attributes_do_not_disturb_a_tombstone(self) -> None:
        """An image carrying every other attribute type still yields its id."""
        entity_id = str(uuid4())
        record = stream_record(part_id=entity_id)
        record["dynamodb"]["NewImage"].update(
            {
                "meta": {"M": {"k": {"S": "v"}}},
                "items": {"L": [{"N": "1"}]},
                "names": {"SS": ["a"]},
                "nums": {"NS": ["1"]},
                "blobs": {"BS": [b"x"]},
                "blob": {"B": b"y"},
            }
        )
        assert part_id_from_record(record) == UUID(entity_id)

    def test_a_malformed_id_is_ignored_rather_than_raising(self) -> None:
        """An unparseable id is ignored rather than raising."""
        record = stream_record()
        record["dynamodb"]["NewImage"]["id"] = {"S": "not-a-uuid"}
        assert part_id_from_record(record) is None

    def test_a_missing_id_is_ignored(self) -> None:
        """A record with no id is ignored."""
        record = stream_record()
        del record["dynamodb"]["NewImage"]["id"]
        assert part_id_from_record(record) is None


class TestGrouping:
    """How stream records collapse into one unit of work per part."""

    def test_many_records_on_one_part_collapse_to_one_unit(self) -> None:
        """Many records on one part collapse to one unit carrying every sequence number."""
        part_id = str(uuid4())
        records = [stream_record(part_id=part_id, sequence_number=str(n), previously_deleted=False) for n in range(5)]
        grouped = group_records_by_part(records)
        assert list(grouped) == [UUID(part_id)]
        assert grouped[UUID(part_id)] == ["0", "1", "2", "3", "4"]

    def test_records_for_different_parts_stay_separate(self) -> None:
        """Records for different parts stay in separate units."""
        first, second = str(uuid4()), str(uuid4())
        grouped = group_records_by_part(
            [
                stream_record(part_id=first, sequence_number="1"),
                stream_record(part_id=second, sequence_number="2"),
            ]
        )
        assert set(grouped) == {UUID(first), UUID(second)}

    def test_the_sequence_number_falls_back_to_the_nested_one(self) -> None:
        """The nested sequence number is used when the top level one is absent."""
        record = stream_record(sequence_number="42")
        del record["sequenceNumber"]
        grouped = group_records_by_part([record])
        assert list(grouped.values()) == [["42"]]


class TestStreamHalf:
    """The producer half: tombstones become one queue message per part."""

    def test_a_tombstone_is_enqueued_once(self) -> None:
        """A tombstone is enqueued once, on the configured queue."""
        part_id = str(uuid4())
        client = FakeSqs()
        failures = process_stream_records(client, QUEUE_URL, [stream_record(part_id=part_id)])
        assert failures == []
        assert client.sent_part_ids == [part_id]
        assert client.sent[0]["QueueUrl"] == QUEUE_URL

    def test_the_message_body_carries_only_the_part_id(self) -> None:
        """A snapshot of the related rows would let a retry act on stale state."""
        part_id = uuid4()
        payload = json.loads(message_body(part_id))
        assert payload == {"version": MESSAGE_VERSION, "kind": MESSAGE_KIND, "part_id": str(part_id)}

    def test_fifty_records_on_one_part_send_one_message(self) -> None:
        """Fifty records on one part still send one message."""
        part_id = str(uuid4())
        client = FakeSqs()
        records = [stream_record(part_id=part_id, sequence_number=str(n)) for n in range(50)]
        process_stream_records(client, QUEUE_URL, records)
        assert len(client.sent) == 1

    def test_a_failed_send_reports_every_record_that_asked_for_it(self) -> None:
        """A failed send reports every record that asked for it."""
        part_id = str(uuid4())
        client = FakeSqs()
        client.fail_for.add(part_id)
        records = [stream_record(part_id=part_id, sequence_number=str(n)) for n in range(3)]
        failures = process_stream_records(client, QUEUE_URL, records)
        assert failures == ["0", "1", "2"]

    def test_one_failing_part_does_not_stop_the_others(self) -> None:
        """One failing part does not stop the others from being enqueued."""
        bad, good = str(uuid4()), str(uuid4())
        client = FakeSqs()
        client.fail_for.add(bad)
        failures = process_stream_records(
            client,
            QUEUE_URL,
            [
                stream_record(part_id=bad, sequence_number="1"),
                stream_record(part_id=good, sequence_number="2"),
            ],
        )
        assert failures == ["1"]
        assert client.sent_part_ids == [good]

    def test_handle_stream_returns_the_mapping_contract(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """handle_stream returns the batchItemFailures shape the mapping expects."""
        monkeypatch.setenv("PART_PURGE_QUEUE_URL", QUEUE_URL)
        client = FakeSqs()
        result = handle_stream({"Records": [stream_record()]}, client)
        assert result == {"batchItemFailures": []}

    def test_a_missing_queue_url_raises_rather_than_acking(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Acking a batch with nothing enqueued is exactly the loss this avoids."""
        monkeypatch.delenv("PART_PURGE_QUEUE_URL", raising=False)
        with pytest.raises(RuntimeError, match="PART_PURGE_QUEUE_URL"):
            handle_stream({"Records": [stream_record()]}, FakeSqs())


class TestQueueHalf:
    """The drainer half: one message removes every row referencing the part."""

    def test_a_message_drains_all_four_tables(self) -> None:
        """One message drains all four cascade tables."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        failures = process_queue_records(repos, [queue_record(part_id=part_id)])
        assert failures == []
        assert repos.is_empty_for(part_id)

    def test_the_counts_are_reported(self) -> None:
        """The cascade reports a per table count of what it removed."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        removed = purge_related_rows(repos, UUID(part_id))
        assert removed == {"votes": 3, "reports": 1, "build_list_parts": 2, "part_price_alerts": 2}

    def test_a_failing_cascade_reports_its_message(self) -> None:
        """A failing cascade reports its own message id."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        repos.reports.fail_for.add(part_id)
        failures = process_queue_records(repos, [queue_record(part_id=part_id, message_id="m9")])
        assert failures == ["m9"]

    def test_one_failing_message_does_not_stop_the_others(self) -> None:
        """One failing message does not stop the others in the batch."""
        bad, good = str(uuid4()), str(uuid4())
        repos = FakeRepos(
            votes=FakeDeleteForEntities({bad: 1, good: 1}),
            reports=FakeDeleteForEntities({bad: 1, good: 1}),
            build_list_parts=FakeBuildListParts({bad: ["x"], good: ["y"]}),
            part_price_alerts=FakeAlerts({bad: 1, good: 1}),
        )
        repos.votes.fail_for.add(bad)
        failures = process_queue_records(
            repos,
            [queue_record(part_id=bad, message_id="m1"), queue_record(part_id=good, message_id="m2")],
        )
        assert failures == ["m1"]
        assert repos.is_empty_for(good)

    def test_an_unreadable_body_is_dropped_rather_than_retried(self) -> None:
        """Five receives on a message no retry can fix would only spend the DLQ."""
        record = queue_record()
        record["body"] = "not json at all"
        assert process_queue_records(build_world(str(uuid4())), [record]) == []

    def test_a_body_without_a_part_id_is_dropped(self) -> None:
        """A body carrying no part id is dropped rather than retried."""
        record = queue_record()
        record["body"] = json.dumps({"version": 1, "kind": MESSAGE_KIND})
        assert process_queue_records(build_world(str(uuid4())), [record]) == []

    def test_a_malformed_part_id_is_dropped(self) -> None:
        """A body carrying an unparseable part id is dropped rather than retried."""
        record = queue_record()
        record["body"] = json.dumps({"version": 1, "kind": MESSAGE_KIND, "part_id": "nope"})
        assert process_queue_records(build_world(str(uuid4())), [record]) == []

    def test_part_id_from_message_round_trips(self) -> None:
        """A message body round trips back to its part id."""
        part_id = uuid4()
        assert part_id_from_message(message_body(part_id)) == part_id

    def test_handle_queue_returns_the_mapping_contract(self) -> None:
        """handle_queue returns the batchItemFailures shape the mapping expects."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        result = handle_queue({"Records": [queue_record(part_id=part_id)]}, repos)
        assert result == {"batchItemFailures": []}


class TestEventDiscrimination:
    """Telling an SQS event apart from a stream event on the shared entrypoint."""

    def test_an_sqs_event_is_recognised(self) -> None:
        """An SQS event is routed to the queue half."""
        assert is_queue_event({"Records": [queue_record()]}) is True

    def test_a_stream_event_is_recognised(self) -> None:
        """A stream event is routed to the producer half."""
        assert is_queue_event({"Records": [stream_record()]}) is False

    def test_an_empty_batch_is_treated_as_a_stream_event(self) -> None:
        """Arbitrary, and consequence free: both halves answer it with no work."""
        assert is_queue_event({"Records": []}) is False


class TestIdempotency:
    """The property the whole design rests on. Mandatory per the row's brief."""

    def test_replaying_one_message_converges(self) -> None:
        """Replaying one message converges rather than failing."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        record = queue_record(part_id=part_id)

        assert process_queue_records(repos, [record]) == []
        assert repos.is_empty_for(part_id)

        assert process_queue_records(repos, [record]) == []
        assert repos.is_empty_for(part_id)

    def test_a_replay_issues_no_second_delete(self) -> None:
        """Not merely harmless: the second run writes nothing at all."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        purge_related_rows(repos, UUID(part_id))
        deletes_after_first = len(repos.build_list_parts.deleted)

        removed = purge_related_rows(repos, UUID(part_id))

        assert removed == {"votes": 0, "reports": 0, "build_list_parts": 0, "part_price_alerts": 0}
        assert len(repos.build_list_parts.deleted) == deletes_after_first

    def test_a_cascade_that_failed_midway_completes_on_retry(self) -> None:
        """The half-done case, which is what a retry actually encounters."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        repos.build_list_parts.fail_for.add(part_id)

        assert process_queue_records(repos, [queue_record(part_id=part_id, message_id="m1")]) == ["m1"]
        assert part_id not in repos.votes.rows, "the steps before the failure did run"
        assert repos.build_list_parts.rows[part_id], "the failing step left its rows"

        repos.build_list_parts.fail_for.clear()
        assert process_queue_records(repos, [queue_record(part_id=part_id, message_id="m1")]) == []
        assert repos.is_empty_for(part_id)

    def test_a_bisected_batch_reruns_the_successful_half_safely(self) -> None:
        """A bisected batch re-delivers the records that already succeeded.

        Rerunning them must neither fail nor remove anything else.
        """
        good_a, good_b, bad = str(uuid4()), str(uuid4()), str(uuid4())
        repos = FakeRepos(
            votes=FakeDeleteForEntities({good_a: 1, good_b: 1, bad: 1}),
            reports=FakeDeleteForEntities({good_a: 1, good_b: 1, bad: 1}),
            build_list_parts=FakeBuildListParts({good_a: ["a"], good_b: ["b"], bad: ["c"]}),
            part_price_alerts=FakeAlerts({good_a: 1, good_b: 1, bad: 1}),
        )
        repos.votes.fail_for.add(bad)

        batch = [
            queue_record(part_id=good_a, message_id="m1"),
            queue_record(part_id=good_b, message_id="m2"),
            queue_record(part_id=bad, message_id="m3"),
        ]
        assert process_queue_records(repos, batch) == ["m3"]
        assert repos.is_empty_for(good_a)
        assert repos.is_empty_for(good_b)

        repos.votes.fail_for.clear()
        assert process_queue_records(repos, batch) == []
        assert repos.is_empty_for(good_a)
        assert repos.is_empty_for(good_b)
        assert repos.is_empty_for(bad)

    def test_enqueueing_twice_is_safe_because_draining_twice_is(self) -> None:
        """Which is what lets the producer send without deduplication."""
        part_id = str(uuid4())
        client = FakeSqs()
        record = stream_record(part_id=part_id)
        process_stream_records(client, QUEUE_URL, [record])
        process_stream_records(client, QUEUE_URL, [record])
        assert client.sent_part_ids == [part_id, part_id]

        repos = build_world(part_id)
        records = [queue_record(part_id=part_id, message_id="m1"), queue_record(part_id=part_id, message_id="m2")]
        assert process_queue_records(repos, records) == []
        assert repos.is_empty_for(part_id)


class TestAgainstRealRepositories:
    """The same cascade against moto, so the fakes are checked against reality."""

    def test_the_cascade_removes_every_referencing_row(self, dynamo_tables: Any) -> None:
        """The unstubbed cascade removes the rows in all four real repositories."""
        from app.common.db.dynamo.build_lists import (
            BuildList,
            BuildListPart,
            BuildListPartRepository,
            BuildListRepository,
        )
        from app.common.db.dynamo.moderation import (
            Report,
            ReportRepository,
            Vote,
            VoteRepository,
        )
        from app.common.db.dynamo.part_price_alerts import PartPriceAlert, PartPriceAlertRepository

        part_id = uuid4()
        user_id = uuid4()

        votes = VoteRepository()
        reports = ReportRepository()
        build_lists = BuildListRepository()
        build_list_parts = BuildListPartRepository()
        alerts = PartPriceAlertRepository()

        votes.put(Vote(entity_type="part", entity_id=part_id, user_id=user_id, vote_type="upvote"))
        reports.put(Report(entity_type="part", entity_id=part_id, user_id=user_id, reason="spam", description="x"))
        build_list = build_lists.put(BuildList(name="A list", user_id=user_id))
        build_list_parts.put(BuildListPart(build_list_id=build_list.id, part_id=part_id, added_by=user_id))
        alerts.put(PartPriceAlert(part_id=part_id, user_id=user_id, threshold_cents=100))

        class RealRepos:
            """A bundle over the real repositories this test seeded."""

            def __init__(self) -> None:
                """Hold the four seeded repositories."""
                self.votes = votes
                self.reports = reports
                self.build_list_parts = build_list_parts
                self.part_price_alerts = alerts

        repos = RealRepos()

        removed = purge_related_rows(repos, part_id)
        assert removed["votes"] == 1
        assert removed["reports"] == 1
        assert removed["build_list_parts"] == 1
        assert removed["part_price_alerts"] == 1

        assert votes.for_entities("part", [part_id]).get(part_id, []) == []
        assert list(reports.for_entity("part", part_id)) == []
        assert build_list_parts.query_all("part_id-index", part_id, reason="completeness-check") == []
        assert alerts.list_by_part(part_id) == []

    def test_the_replay_against_real_repositories_writes_nothing(self, dynamo_tables: Any) -> None:
        """The idempotency argument, checked against real DynamoDB semantics."""
        from app.common.db.dynamo.build_lists import BuildListPartRepository
        from app.common.db.dynamo.moderation import (
            Report,
            ReportRepository,
            Vote,
            VoteRepository,
        )
        from app.common.db.dynamo.part_price_alerts import PartPriceAlertRepository

        part_id = uuid4()
        user_id = uuid4()
        votes = VoteRepository()
        reports = ReportRepository()
        votes.put(Vote(entity_type="part", entity_id=part_id, user_id=user_id, vote_type="upvote"))
        reports.put(Report(entity_type="part", entity_id=part_id, user_id=user_id, reason="spam", description="x"))

        class RealRepos:
            """A bundle over the real repositories this test seeded."""

            def __init__(self) -> None:
                """Hold the four seeded repositories."""
                self.votes = votes
                self.reports = reports
                self.build_list_parts = BuildListPartRepository()
                self.part_price_alerts = PartPriceAlertRepository()

        repos = RealRepos()
        assert purge_related_rows(repos, part_id)["votes"] == 1

        second = purge_related_rows(repos, part_id)
        assert second == {"votes": 0, "reports": 0, "build_list_parts": 0, "part_price_alerts": 0}


class TestEntrypoint:
    """The shared Lambda entrypoint: routing, failure reporting, and bundle scope."""

    @staticmethod
    def client(monkeypatch: pytest.MonkeyPatch, repos: Any, sqs: Any) -> Any:
        """A test client over the entrypoint with its repositories and SQS stubbed."""
        from fastapi.testclient import TestClient

        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        monkeypatch.setattr(entrypoint, "repositories", lambda: repos)
        monkeypatch.setattr(entrypoint, "sqs_client", lambda: sqs)
        return TestClient(entrypoint.app, raise_server_exceptions=False)

    def test_health_is_served(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The health route answers."""
        client = self.client(monkeypatch, build_world(str(uuid4())), FakeSqs())
        assert client.get("/health").status_code == 200

    def test_a_stream_event_is_routed_to_the_producer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A stream event posted to /events enqueues rather than cascading."""
        monkeypatch.setenv("PART_PURGE_QUEUE_URL", QUEUE_URL)
        part_id = str(uuid4())
        sqs = FakeSqs()
        client = self.client(monkeypatch, build_world(part_id), sqs)

        response = client.post("/events", json={"Records": [stream_record(part_id=part_id)]})

        assert response.status_code == 200
        assert response.json() == {"batchItemFailures": []}
        assert sqs.sent_part_ids == [part_id]

    def test_a_queue_event_is_routed_to_the_drainer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A queue event posted to /events cascades and sends nothing."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        sqs = FakeSqs()
        client = self.client(monkeypatch, repos, sqs)

        response = client.post("/events", json={"Records": [queue_record(part_id=part_id)]})

        assert response.status_code == 200
        assert response.json() == {"batchItemFailures": []}
        assert repos.is_empty_for(part_id)
        assert sqs.sent == [], "the queue half sends nothing"

    def test_a_partial_failure_is_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A failing message comes back as a batchItemFailures entry with a 200."""
        part_id = str(uuid4())
        repos = build_world(part_id)
        repos.votes.fail_for.add(part_id)
        client = self.client(monkeypatch, repos, FakeSqs())

        response = client.post("/events", json={"Records": [queue_record(part_id=part_id, message_id="m7")]})

        assert response.status_code == 200
        assert response.json() == {"batchItemFailures": [{"itemIdentifier": "m7"}]}

    def test_an_unexpected_error_is_a_500(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`AWS_LWA_ERROR_STATUS_CODES=500-599` turns this into a function error."""
        from fastapi.testclient import TestClient

        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        def explode() -> Any:
            """Fail while building the bundle."""
            msg = "the bundle could not be built"
            raise RuntimeError(msg)

        monkeypatch.setattr(entrypoint, "repositories", explode)
        client = TestClient(entrypoint.app, raise_server_exceptions=False)
        response = client.post("/events", json={"Records": [queue_record()]})
        assert response.status_code >= 500

    def test_a_malformed_body_is_a_500(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A body that is not JSON is a 500 rather than an ack."""
        client = self.client(monkeypatch, build_world(str(uuid4())), FakeSqs())
        response = client.post("/events", content=b"not json at all", headers={"content-type": "application/json"})
        assert response.status_code >= 500

    def test_the_service_name_distinguishes_it(self) -> None:
        """The consumer's service name is distinct from the domain's."""
        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        assert f"{entrypoint.DOMAIN.service_name}-part-purge-consumer" == entrypoint.SERVICE_NAME
        assert entrypoint.DOMAIN.service_name != entrypoint.SERVICE_NAME

    def test_the_events_path_matches_the_adapter_contract(self) -> None:
        """The events path is /events and is actually mounted."""
        from fastapi.testclient import TestClient
        from webbpulse.events import events_path

        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        assert events_path() == "/events"
        batch = {"Records": [{"eventSource": "aws:sqs", "messageId": "m1", "body": "{}"}]}
        assert TestClient(entrypoint.app).post(events_path(), json=batch).status_code == 200

    def test_neither_cors_nor_the_rate_limiter_is_mounted(self) -> None:
        """The limiter would write to a table this function has no grant for."""
        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        mounted = {getattr(middleware.cls, "__name__", "") for middleware in entrypoint.app.user_middleware}
        assert "CORSMiddleware" not in mounted
        assert not any("RateLimit" in name for name in mounted)

    @pytest.fixture
    def fresh_repositories(self) -> Iterator[None]:
        """Drop the memoised repository bundle around a test, so none built here outlives it."""
        from app.domains.catalog.consumers.part_purge_entrypoint import repositories

        repositories.cache_clear()
        yield
        repositories.cache_clear()

    @pytest.mark.usefixtures("fresh_repositories")
    def test_the_bundle_is_memoised(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The repository bundle is built once and reused."""
        from app.domains.catalog.consumers import part_purge_entrypoint as entrypoint

        built: list[int] = []

        class FakeRegistry:
            """Counts bundle builds and returns a placeholder."""

            def bundle(self, names: Any, *, name: str = "all") -> Any:
                """Count one build and return a placeholder."""
                built.append(1)
                return object()

        monkeypatch.setattr("app.common.api.dependencies.repositories.REPOSITORY_REGISTRY", FakeRegistry())
        assert entrypoint.repositories() is entrypoint.repositories()
        assert len(built) == 1

    def test_the_bundle_carries_the_four_cascade_tables_and_nothing_else(self) -> None:
        """The consumer declares exactly the four cascade repositories.

        That is the narrowing this split was for.
        """
        from app.domains.catalog.consumers.part_purge_entrypoint import REPOSITORIES

        assert set(REPOSITORIES) == {
            "build_list_parts",
            "votes",
            "reports",
            "part_price_alerts",
        }

    def test_the_domains_that_gave_up_the_cascade_tables_no_longer_carry_them(self) -> None:
        """The domains that gave up the cascade tables no longer declare them.

        This is asserted from their own side.
        """
        from app.common.composition.domains import DOMAINS

        assert "build_list_parts" not in DOMAINS["catalog"].repositories
        assert "reports" not in DOMAINS["catalog"].repositories
        assert "part_price_alerts" not in DOMAINS["catalog"].repositories
        assert "build_list_parts" not in DOMAINS["admin"].repositories
        assert "reports" not in DOMAINS["build-lists"].repositories
        assert "part_price_alerts" not in DOMAINS["build-lists"].repositories
        assert "part_price_alerts" in DOMAINS["admin"].repositories


class TestDeliveredShape:
    """Records shaped exactly as the event source mappings send them."""

    def test_a_stream_partial_failure_reports_sequence_numbers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Failures name `dynamodb.SequenceNumber`, never `eventID`, and the good part is still enqueued."""
        monkeypatch.setenv("PART_PURGE_QUEUE_URL", QUEUE_URL)
        bad, good = str(uuid4()), str(uuid4())
        client = FakeSqs()
        client.fail_for.add(bad)
        records = [
            as_delivered(stream_record(part_id=good, sequence_number="100"), "evt-a"),
            as_delivered(stream_record(part_id=bad, sequence_number="200"), "evt-b"),
            as_delivered(stream_record(part_id=bad, sequence_number="300"), "evt-c"),
        ]

        result = handle_stream({"Records": records}, client)

        assert result == {"batchItemFailures": [{"itemIdentifier": "200"}, {"itemIdentifier": "300"}]}
        assert client.sent_part_ids == [good]

    def test_a_queue_partial_failure_reports_message_ids(self) -> None:
        """A failed message is reported under its `messageId` and the good one still drains."""
        bad, good = str(uuid4()), str(uuid4())
        repos = FakeRepos(
            votes=FakeDeleteForEntities({bad: 1, good: 1}),
            reports=FakeDeleteForEntities({bad: 1, good: 1}),
            build_list_parts=FakeBuildListParts({bad: ["x"], good: ["y"]}),
            part_price_alerts=FakeAlerts({bad: 1, good: 1}),
        )
        repos.votes.fail_for.add(bad)
        records = [
            queue_record(part_id=bad, message_id="m-bad"),
            queue_record(part_id=good, message_id="m-good"),
        ]

        result = handle_queue({"Records": records}, repos)

        assert result == {"batchItemFailures": [{"itemIdentifier": "m-bad"}]}
        assert repos.is_empty_for(good)

    def test_bool_and_map_attributes_arrive_through_the_stream(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The `BOOL` tombstone flag arrives next to an `M` attribute and the part is enqueued."""
        monkeypatch.setenv("PART_PURGE_QUEUE_URL", QUEUE_URL)
        part_id = str(uuid4())
        record = stream_record(part_id=part_id, sequence_number="9")
        record["dynamodb"]["NewImage"]["meta"] = {"M": {"origin": {"S": "web"}, "flags": {"L": [{"BOOL": True}]}}}
        client = FakeSqs()

        result = handle_stream({"Records": [as_delivered(record, "evt-1")]}, client)

        assert result == {"batchItemFailures": []}
        assert client.sent_part_ids == [part_id]
