import logging
from collections import defaultdict
from datetime import timedelta
from typing import Optional, Union
from uuid import UUID

from fastapi import HTTPException, status

from app.api.dependencies.repositories import Repositories, get_repositories
from app.api.schemas.vote import EntityType, FlaggedEntitySummary, VoteCreate, VoteSummary, VoteType
from app.api.services.car_generation_service import CarGenerationService
from app.db.dynamo.builds import BuildList, Report, Vote
from app.db.dynamo.catalog import CarGeneration, Part
from app.db.dynamo.errors import ItemNotFound
from app.db.dynamo.models import utc_now

VotableEntity = Union[CarGeneration, BuildList, Part]

FLAG_MIN_VOTES = 5
FLAG_DOWNVOTE_RATIO = 0.3
FLAG_RECENT_DOWNVOTES = 3
FLAG_RECENT_WINDOW = timedelta(days=7)


def count_votes(votes: list[Vote]) -> tuple[int, int]:
    upvotes = sum(1 for vote in votes if vote.vote_type == VoteType.UPVOTE.value)
    downvotes = sum(1 for vote in votes if vote.vote_type == VoteType.DOWNVOTE.value)
    return upvotes, downvotes


class VoteService:
    def __init__(self, repos: Optional[Repositories] = None) -> None:
        self.repos = repos or get_repositories()

    def _find_entity(self, entity_type: EntityType, entity_id: UUID) -> Optional[VotableEntity]:
        if entity_type == EntityType.CAR_GENERATION:
            return self.repos.car_generations.get(str(entity_id))
        if entity_type == EntityType.BUILD_LIST:
            return self.repos.build_lists.get(str(entity_id))
        return self.repos.parts.get(str(entity_id))

    def _require_entity(self, entity_type: EntityType, entity_id: UUID) -> VotableEntity:
        entity = self._find_entity(entity_type, entity_id)
        if entity is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"{entity_type.value.title()} not found"
            )
        return entity

    def _sync_part_net_votes(self, entity_type: EntityType, entity_id: UUID) -> None:
        if entity_type != EntityType.PART:
            return
        upvotes, downvotes = count_votes(self.repos.votes.list_for_entity(entity_type.value, entity_id))
        try:
            self.repos.parts.update(str(entity_id), net_votes=upvotes - downvotes)
        except ItemNotFound:
            pass

    def vote_on_entity(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: UUID,
        vote_data: VoteCreate,
        logger: logging.Logger,
    ) -> Vote:
        self._require_entity(entity_type, entity_id)
        existing = self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)
        if existing is not None:
            vote = self.repos.votes.update(str(existing.id), vote_type=vote_data.vote_type.value)
            logger.info(f"Vote updated: user {user_id} {vote_data.vote_type.value} on {entity_type.value} {entity_id}")
        else:
            vote = self.repos.votes.create(
                Vote(
                    user_id=user_id,
                    vote_type=vote_data.vote_type.value,
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                )
            )
            logger.info(f"Vote created: user {user_id} {vote_data.vote_type.value} on {entity_type.value} {entity_id}")
        self._sync_part_net_votes(entity_type, entity_id)
        return vote

    def remove_vote(self, entity_type: EntityType, entity_id: UUID, user_id: UUID, logger: logging.Logger) -> bool:
        existing = self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)
        if existing is None:
            return False
        self.repos.votes.delete(str(existing.id))
        self._sync_part_net_votes(entity_type, entity_id)
        logger.info(f"Vote removed: user {user_id} on {entity_type.value} {entity_id}")
        return True

    def get_vote_summary(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: Optional[UUID] = None,
        logger: Optional[logging.Logger] = None,
    ) -> VoteSummary:
        self._require_entity(entity_type, entity_id)
        votes = self.repos.votes.list_for_entity(entity_type.value, entity_id)
        upvotes, downvotes = count_votes(votes)
        user_vote = None
        if user_id is not None:
            user_vote = next((vote.vote_type for vote in votes if vote.user_id == user_id), None)
        return VoteSummary(
            entity_id=entity_id,
            entity_type=entity_type.value,
            upvotes=upvotes,
            downvotes=downvotes,
            total_votes=upvotes + downvotes,
            vote_score=upvotes - downvotes,
            user_vote=user_vote,
        )

    def _entity_name(self, entity: VotableEntity) -> str:
        if isinstance(entity, CarGeneration):
            read = CarGenerationService(self.repos).hydrate_one(entity)
            return f"{read.car_make_name} {read.car_model_name} {read.generation_name} ({read.start_year}-{read.end_year})"
        return str(entity.name)

    def _has_pending_reports(self, entity_type: EntityType, entity_id: UUID) -> bool:
        reports: list[Report] = self.repos.reports.list_for_entity(entity_type.value, entity_id)
        return any(report.status == "pending" for report in reports)

    def get_flagged_entities(
        self,
        entity_type: EntityType,
        limit: int = 50,
        logger: Optional[logging.Logger] = None,
    ) -> list[FlaggedEntitySummary]:
        votes_by_entity: dict[UUID, list[Vote]] = defaultdict(list)
        for vote in self.repos.votes.list_by_entity_type(entity_type.value):
            votes_by_entity[vote.entity_id].append(vote)

        now = utc_now()
        recent_cutoff = now - FLAG_RECENT_WINDOW
        candidates: list[tuple[float, int, UUID, int, int]] = []
        for entity_id, votes in votes_by_entity.items():
            upvotes, downvotes = count_votes(votes)
            total = upvotes + downvotes
            if total < FLAG_MIN_VOTES:
                continue
            recent_downvotes = sum(
                1
                for vote in votes
                if vote.vote_type == VoteType.DOWNVOTE.value and vote.created_at >= recent_cutoff
            )
            ratio = downvotes / total
            if ratio >= FLAG_DOWNVOTE_RATIO or recent_downvotes >= FLAG_RECENT_DOWNVOTES:
                candidates.append((ratio, recent_downvotes, entity_id, upvotes, downvotes))

        candidates.sort(key=lambda row: (-row[0], -row[1], str(row[2])))

        flagged: list[FlaggedEntitySummary] = []
        for ratio, recent_downvotes, entity_id, upvotes, downvotes in candidates[:limit]:
            entity = self._find_entity(entity_type, entity_id)
            if entity is None:
                continue
            flagged.append(
                FlaggedEntitySummary(
                    entity_id=entity_id,
                    entity_type=entity_type.value,
                    entity_name=self._entity_name(entity),
                    entity_description=getattr(entity, "description", None),
                    upvotes=upvotes,
                    downvotes=downvotes,
                    total_votes=upvotes + downvotes,
                    vote_score=upvotes - downvotes,
                    downvote_ratio=ratio,
                    recent_downvotes=recent_downvotes,
                    has_reports=self._has_pending_reports(entity_type, entity_id),
                    created_at=entity.created_at,
                    flagged_at=now,
                )
            )
        if logger:
            logger.info(f"Found {len(flagged)} flagged {entity_type.value} entities")
        return flagged
