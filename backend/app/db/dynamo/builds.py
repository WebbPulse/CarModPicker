from datetime import datetime
from typing import Iterable, TypeVar
from uuid import UUID

from boto3.dynamodb.conditions import Attr
from pydantic import Field
from uuid6 import uuid7

from app.db.dynamo.catalog import CatalogRepository
from app.db.dynamo.models import DynamoModel, TimestampedDynamoModel, utc_now
from app.db.dynamo.repository import RangeCondition
from app.db.dynamo.serialization import composite_key
from app.db.dynamo.tables import (
    BUILD_LIST_LABOR_ESTIMATES,
    BUILD_LIST_PARTS,
    BUILD_LIST_PHASES,
    BUILD_LISTS,
    BUILD_LOG_POSTS,
    BUILD_LOGS,
    REPORTS,
    VOTES,
)


class BuildList(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    name: str
    description: str | None = None
    image_urls: list[str] | None = None
    car_id: UUID | None = None
    user_id: UUID
    base_price_cents: int = 0


class BuildListPart(DynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    build_list_id: UUID
    part_id: UUID
    added_by: UUID
    quantity: int = 1
    notes: str | None = None
    purchased: bool = False
    added_at: datetime = Field(default_factory=utc_now)
    build_list_phase_id: UUID | None = None


class BuildListPhase(DynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    build_list_id: UUID
    name: str
    sort_order: int = 0


class BuildListLaborEstimate(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    build_list_id: UUID
    build_list_phase_id: UUID | None = None
    name: str
    description: str | None = None
    cost_cents: int = 0
    sort_order: int = 0


class BuildLog(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    build_list_id: UUID
    title: str


class BuildLogPost(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    build_log_id: UUID
    user_id: UUID | None = None
    content: str


class Vote(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    user_id: UUID
    vote_type: str
    entity_type: str
    entity_id: UUID


class Report(TimestampedDynamoModel):
    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    user_id: UUID
    entity_type: str
    entity_id: UUID
    reason: str
    description: str | None = None
    status: str = "pending"
    admin_notes: str | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None


TEntityBound = TypeVar("TEntityBound", Vote, Report)


def entity_key(entity_type: str, entity_id: UUID) -> str:
    return composite_key(entity_type, str(entity_id))


class BuildListRepository(CatalogRepository[BuildList]):
    def __init__(self) -> None:
        super().__init__(BuildList, BUILD_LISTS)

    def list_by_user(self, user_id: UUID) -> list[BuildList]:
        return self.query_all("user_id-created_at-index", str(user_id), scan_forward=False)

    def list_by_car(self, car_id: UUID) -> list[BuildList]:
        return self.query_all("car_id-created_at-index", str(car_id), scan_forward=False)

    def count_by_user(self, user_id: UUID) -> int:
        return len(self.list_by_user(user_id))

    def count_by_car(self, car_id: UUID) -> int:
        return len(self.list_by_car(car_id))


class BuildListPartRepository(CatalogRepository[BuildListPart]):
    def __init__(self) -> None:
        super().__init__(BuildListPart, BUILD_LIST_PARTS)

    def list_by_build_list(self, build_list_id: UUID) -> list[BuildListPart]:
        return self.query_all("build_list_id-added_at-index", str(build_list_id))

    def list_by_build_lists(self, build_list_ids: Iterable[UUID]) -> list[BuildListPart]:
        rows: list[BuildListPart] = []
        for build_list_id in dict.fromkeys(build_list_ids):
            rows.extend(self.list_by_build_list(build_list_id))
        return rows

    def list_by_part(self, part_id: UUID) -> list[BuildListPart]:
        return self.query_all("part_id-index", str(part_id))

    def list_by_added_by(self, user_id: UUID) -> list[BuildListPart]:
        return self.scan_all(filter_expression=Attr("added_by").eq(str(user_id)))

    def get_by_build_list_and_part(self, build_list_id: UUID, part_id: UUID) -> BuildListPart | None:
        for row in self.list_by_build_list(build_list_id):
            if row.part_id == part_id:
                return row
        return None

    def count_build_lists_for_part(self, part_id: UUID) -> int:
        return len({row.build_list_id for row in self.list_by_part(part_id)})

    def unassign_phase(self, build_list_id: UUID, phase_id: UUID) -> None:
        for row in self.list_by_build_list(build_list_id):
            if row.build_list_phase_id == phase_id:
                self.update(str(row.id), build_list_phase_id=None)

    def delete_many(self, rows: Iterable[BuildListPart]) -> None:
        keys = [str(row.id) for row in rows]
        if keys:
            self.batch_delete(keys)

    def delete_for_build_list(self, build_list_id: UUID) -> None:
        self.delete_many(self.list_by_build_list(build_list_id))

    def delete_for_parts(self, part_ids: Iterable[UUID]) -> None:
        for part_id in dict.fromkeys(part_ids):
            self.delete_many(self.list_by_part(part_id))


class BuildListPhaseRepository(CatalogRepository[BuildListPhase]):
    def __init__(self) -> None:
        super().__init__(BuildListPhase, BUILD_LIST_PHASES)

    def list_by_build_list(self, build_list_id: UUID) -> list[BuildListPhase]:
        rows = self.query_all("build_list_id-sort_order-index", str(build_list_id))
        return sorted(rows, key=lambda row: (row.sort_order, str(row.id)))

    def next_sort_order(self, build_list_id: UUID) -> int:
        rows = self.list_by_build_list(build_list_id)
        return max((row.sort_order for row in rows), default=-1) + 1

    def delete_for_build_list(self, build_list_id: UUID) -> None:
        keys = [str(row.id) for row in self.list_by_build_list(build_list_id)]
        if keys:
            self.batch_delete(keys)


class BuildListLaborEstimateRepository(CatalogRepository[BuildListLaborEstimate]):
    def __init__(self) -> None:
        super().__init__(BuildListLaborEstimate, BUILD_LIST_LABOR_ESTIMATES)

    def list_by_build_list(self, build_list_id: UUID) -> list[BuildListLaborEstimate]:
        rows = self.query_all("build_list_id-sort_order-index", str(build_list_id))
        return sorted(rows, key=lambda row: (row.sort_order, str(row.id)))

    def next_sort_order(self, build_list_id: UUID) -> int:
        rows = self.list_by_build_list(build_list_id)
        return max((row.sort_order for row in rows), default=-1) + 1

    def unassign_phase(self, build_list_id: UUID, phase_id: UUID) -> None:
        for row in self.list_by_build_list(build_list_id):
            if row.build_list_phase_id == phase_id:
                self.update(str(row.id), build_list_phase_id=None)

    def delete_for_build_list(self, build_list_id: UUID) -> None:
        keys = [str(row.id) for row in self.list_by_build_list(build_list_id)]
        if keys:
            self.batch_delete(keys)


class BuildLogRepository(CatalogRepository[BuildLog]):
    def __init__(self) -> None:
        super().__init__(BuildLog, BUILD_LOGS)

    def get_by_build_list(self, build_list_id: UUID) -> BuildLog | None:
        return self.first("build_list_id-index", str(build_list_id))

    def delete_for_build_list(self, build_list_id: UUID) -> list[BuildLog]:
        rows = self.query_all("build_list_id-index", str(build_list_id))
        if rows:
            self.batch_delete([str(row.id) for row in rows])
        return rows


class BuildLogPostRepository(CatalogRepository[BuildLogPost]):
    def __init__(self) -> None:
        super().__init__(BuildLogPost, BUILD_LOG_POSTS)

    def list_by_build_log(self, build_log_id: UUID) -> list[BuildLogPost]:
        return self.query_all("build_log_id-created_at-index", str(build_log_id))

    def list_by_user(self, user_id: UUID) -> list[BuildLogPost]:
        return self.query_all("user_id-created_at-index", str(user_id), scan_forward=False)

    def count_by_build_log(self, build_log_id: UUID) -> int:
        return len(self.list_by_build_log(build_log_id))

    def delete_for_build_log(self, build_log_id: UUID) -> None:
        keys = [str(row.id) for row in self.list_by_build_log(build_log_id)]
        if keys:
            self.batch_delete(keys)


class EntityBoundRepository(CatalogRepository[TEntityBound]):
    def list_for_entity(self, entity_type: str, entity_id: UUID) -> list[TEntityBound]:
        return self.query_all("entity_key-user_id-index", entity_key(entity_type, entity_id))

    def list_for_entities(self, entity_type: str, entity_ids: Iterable[UUID]) -> list[TEntityBound]:
        rows: list[TEntityBound] = []
        for entity_id in dict.fromkeys(entity_ids):
            rows.extend(self.list_for_entity(entity_type, entity_id))
        return rows

    def list_for_user_and_entity(self, entity_type: str, entity_id: UUID, user_id: UUID) -> list[TEntityBound]:
        return self.query_all(
            "entity_key-user_id-index",
            entity_key(entity_type, entity_id),
            range_condition=RangeCondition.eq(str(user_id)),
        )

    def list_by_user(self, user_id: UUID) -> list[TEntityBound]:
        return self.query_all("user_id-created_at-index", str(user_id), scan_forward=False)

    def list_by_entity_type(self, entity_type: str) -> list[TEntityBound]:
        return self.scan_all(filter_expression=Attr("entity_type").eq(entity_type))

    def delete_many(self, rows: Iterable[TEntityBound]) -> None:
        keys = [str(row.id) for row in rows]
        if keys:
            self.batch_delete(keys)

    def delete_for_entity(self, entity_type: str, entity_id: UUID) -> None:
        self.delete_many(self.list_for_entity(entity_type, entity_id))

    def delete_for_entities(self, entity_type: str, entity_ids: Iterable[UUID]) -> None:
        self.delete_many(self.list_for_entities(entity_type, entity_ids))

    def delete_for_user(self, user_id: UUID) -> None:
        self.delete_many(self.list_by_user(user_id))


class VoteRepository(EntityBoundRepository[Vote]):
    def __init__(self) -> None:
        super().__init__(Vote, VOTES)

    def get_user_vote(self, entity_type: str, entity_id: UUID, user_id: UUID) -> Vote | None:
        rows = self.list_for_user_and_entity(entity_type, entity_id, user_id)
        return rows[0] if rows else None


class ReportRepository(EntityBoundRepository[Report]):
    def __init__(self) -> None:
        super().__init__(Report, REPORTS)

    def list_by_status(self, status: str) -> list[Report]:
        return self.query_all("status-created_at-index", status, scan_forward=False)
