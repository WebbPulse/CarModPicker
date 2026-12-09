import logging
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies.repositories import Repositories, get_repositories
from app.api.schemas.build_list import BuildListCreate, BuildListUpdate
from app.api.services.base_dynamo_crud_service import BaseDynamoCRUDService
from app.api.utils.subscription_utils import is_user_premium
from app.db.dynamo.builds import BuildList, BuildListPart, BuildListPhase, BuildLog
from app.db.dynamo.users import User as DBUser

FREE_TIER_BUILD_LIST_LIMIT = 1
FREE_TIER_LIMIT_MESSAGE = "Free accounts are limited to 1 build list. Upgrade to premium for unlimited build lists."
BUILD_LIST_ENTITY_TYPE = "build_list"


class BuildListService(BaseDynamoCRUDService[BuildList, BuildListCreate, BuildListUpdate]):
    def __init__(self, repos: Optional[Repositories] = None) -> None:
        self.repos = repos or get_repositories()
        super().__init__(self.repos.build_lists, "build list")

    def _verify_car_exists(self, car_id: UUID) -> None:
        if self.repos.car_generations.get(str(car_id)) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Car not found")

    def _enforce_free_tier_limit(self, db: Session, current_user: DBUser) -> None:
        if is_user_premium(current_user, db):
            return
        if self.repos.build_lists.count_by_user(current_user.id) >= FREE_TIER_BUILD_LIST_LIMIT:
            raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=FREE_TIER_LIMIT_MESSAGE)

    def _create_build_log(self, build_list: BuildList, logger: logging.Logger) -> BuildLog:
        build_log = self.repos.build_logs.create(
            BuildLog(build_list_id=build_list.id, title=f"Build Log: {build_list.name}")
        )
        logger.info(f"Auto-created build log thread {build_log.id} for build list {build_list.id}")
        return build_log

    def get_or_404(self, build_list_id: UUID) -> BuildList:
        return self.get_by_id(build_list_id, allow_public=True)

    def create_build_list(
        self, db: Session, data: BuildListCreate, current_user: DBUser, logger: logging.Logger
    ) -> BuildList:
        self._verify_car_exists(data.car_id)
        self._enforce_free_tier_limit(db, current_user)
        build_list = self.repository.create(BuildList(user_id=current_user.id, **data.model_dump()))
        self._create_build_log(build_list, logger)
        logger.info(f"User {current_user.id} created build list {build_list.id}")
        return build_list

    def update(self, entity_id: UUID, data: BuildListUpdate, current_user: DBUser) -> BuildList:
        if data.car_id is not None:
            self._verify_car_exists(data.car_id)
        return super().update(entity_id, data, current_user)

    def delete(self, entity_id: UUID, current_user: DBUser) -> BuildList:
        build_list = self.get_or_404(entity_id)
        if not self.can_modify(build_list, current_user):
            raise self.forbidden("delete")
        self.purge(build_list)
        return build_list

    def purge(self, build_list: BuildList) -> None:
        repos = self.repos
        repos.build_list_parts.delete_for_build_list(build_list.id)
        repos.build_list_phases.delete_for_build_list(build_list.id)
        repos.build_list_labor_estimates.delete_for_build_list(build_list.id)
        for build_log in repos.build_logs.delete_for_build_list(build_list.id):
            repos.build_log_posts.delete_for_build_log(build_log.id)
        repos.votes.delete_for_entity(BUILD_LIST_ENTITY_TYPE, build_list.id)
        repos.reports.delete_for_entity(BUILD_LIST_ENTITY_TYPE, build_list.id)
        self.repository.delete(str(build_list.id))

    def purge_for_user(self, user_id: UUID) -> None:
        for build_list in self.repos.build_lists.list_by_user(user_id):
            self.purge(build_list)

    def get_build_lists_by_car(self, car_id: UUID) -> list[BuildList]:
        return self.repos.build_lists.list_by_car(car_id)

    def get_build_lists_by_user(self, user_id: UUID) -> list[BuildList]:
        return self.repos.build_lists.list_by_user(user_id)

    def count_by_user(self, user_id: UUID) -> int:
        return self.repos.build_lists.count_by_user(user_id)

    def copy_build_list(
        self,
        db: Session,
        build_list_id: UUID,
        current_user: DBUser,
        logger: logging.Logger,
        new_name: Optional[str] = None,
    ) -> BuildList:
        original = self.get_or_404(build_list_id)
        self._enforce_free_tier_limit(db, current_user)
        copied = self.repository.create(
            BuildList(
                name=new_name or f"Copy of {original.name}",
                description=original.description,
                car_id=original.car_id,
                user_id=current_user.id,
                image_urls=list(original.image_urls) if original.image_urls else None,
                base_price_cents=original.base_price_cents,
            )
        )
        self._create_build_log(copied, logger)

        phase_ids: dict[UUID, UUID] = {}
        for phase in self.repos.build_list_phases.list_by_build_list(original.id):
            new_phase = self.repos.build_list_phases.create(
                BuildListPhase(build_list_id=copied.id, name=phase.name, sort_order=phase.sort_order)
            )
            phase_ids[phase.id] = new_phase.id

        for part in self.repos.build_list_parts.list_by_build_list(original.id):
            self.repos.build_list_parts.create(
                BuildListPart(
                    build_list_id=copied.id,
                    part_id=part.part_id,
                    added_by=current_user.id,
                    quantity=part.quantity,
                    notes=part.notes,
                    build_list_phase_id=(
                        phase_ids.get(part.build_list_phase_id) if part.build_list_phase_id is not None else None
                    ),
                )
            )

        logger.info(f"User {current_user.id} copied build list {original.id} to {copied.id}")
        return copied


build_list_service = BuildListService()
