"""Pins the invariant that every build list is created with a build log."""

from __future__ import annotations

import logging
from typing import Any

from app.common.api.schemas.build_list import BuildListCreate
from app.common.db.dynamo.build_lists import BuildListRepository
from app.common.db.dynamo.build_logs import BuildLogRepository
from app.common.db.dynamo.users import User
from app.domains.build_lists.services.build_list_service import BuildListService
from tests.conftest import create_car_orm_in_db

logger = logging.getLogger(__name__)


def test_new_build_list_has_eager_build_log(db_session: Any, test_user: User) -> None:
    """Seed a BuildList via the service; assert a BuildLog row exists (D-23)."""
    car = create_car_orm_in_db(
        db_session,
        make="Honda",
        model="Civic",
        generation_name="10th Gen",
        start_year=2016,
        end_year=2021,
    )
    assert car is not None

    svc = BuildListService()
    payload = BuildListCreate(name="test-eager-create", description="seed", car_id=car.id)
    bl = svc.create(payload, test_user, logger=logger)

    build_log = BuildLogRepository().for_build_list(bl.id)
    assert build_log is not None, f"BuildList {bl.id} has no eager BuildLog"
    assert build_log.title == "Build Log: test-eager-create"


def test_no_orphan_build_lists(db_session: Any, premium_test_user: User) -> None:
    """No build list exists without a build log, checked across several seeded lists."""
    car = create_car_orm_in_db(
        db_session,
        make="Toyota",
        model="Supra",
        generation_name="A90",
        start_year=2019,
        end_year=2025,
    )
    assert car is not None

    svc = BuildListService()
    for i in range(3):
        svc.create(
            BuildListCreate(name=f"seed-orphan-test-{i}", description=None, car_id=car.id),
            premium_test_user,
            logger=logger,
        )

    logged_ids = {log.build_list_id for log in BuildLogRepository().scan_all(reason="completeness-check")}
    orphans = [bl.id for bl in BuildListRepository().scan_all(reason="completeness-check") if bl.id not in logged_ids]
    assert orphans == [], f"{len(orphans)} build lists lack a build_log: {orphans}"
