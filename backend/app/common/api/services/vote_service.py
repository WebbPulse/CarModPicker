"""Unified vote service for all entity types."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from app.common.api.dependencies.repositories import Repositories, get_repositories
from app.common.api.schemas.vote import (
    EntityType,
    FlaggedEntitySummary,
    VoteCreate,
    VoteMutationResult,
    VoteRead,
    VoteSummary,
)
from app.common.db.dynamo import ConditionFailed
from app.common.db.dynamo.build_lists import BuildList as DBBuildList
from app.common.db.dynamo.catalog import CarGeneration, Part
from app.common.db.dynamo.moderation import DOWNVOTE, Vote, vote_id_for
from app.common.db.dynamo.tombstones import drop_tombstoned_values

VotableEntity = CarGeneration | DBBuildList | Part

FLAG_MIN_VOTES = 5
FLAG_DOWNVOTE_RATIO = 0.3
FLAG_RECENT_DOWNVOTES = 3
FLAG_RECENT_WINDOW = timedelta(days=7)


class VoteService:
    """Unified vote service for all entity types.

    This service handles voting operations for cars, build lists, and global parts
    using the unified Vote model in DynamoDB.
    """

    def __init__(self, repos: Repositories | None = None) -> None:
        """Initialize the unified vote service."""
        self.repos = repos or get_repositories()

    def vote_on_entity(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: UUID,
        vote_data: VoteCreate,
        logger: logging.Logger,
    ) -> VoteMutationResult:
        """Vote on an entity (car, build list, or global part), replacing any earlier vote.

        A concurrent request that creates the vote first makes this one an update, so a
        user never holds two votes on one entity.

        Args:
            entity_type: The kind of entity voted on.
            entity_id: The entity voted on.
            user_id: The voter.
            vote_data: The vote to store.
            logger: Where to record the outcome.

        Returns:
            The created or updated vote alongside the entity's tallies as of this write.

        Raises:
            HTTPException: 404 if the entity doesn't exist.
        """
        self._get_entity_or_404(entity_type, entity_id)

        existing_vote = self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)
        if existing_vote:
            vote = self.repos.votes.update(existing_vote.id, vote_type=vote_data.vote_type.value)
            logger.info("Vote updated: %s by user %s on %s %s", vote.id, user_id, entity_type.value, entity_id)
            return self._mutation_result(entity_type, entity_id, vote)

        vote_id = vote_id_for(entity_type.value, entity_id, user_id)
        try:
            vote = self.repos.votes.create(
                Vote(
                    id=vote_id,
                    user_id=user_id,
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                    vote_type=vote_data.vote_type.value,
                )
            )
        except ConditionFailed:
            vote = self.repos.votes.update(vote_id, vote_type=vote_data.vote_type.value)
            logger.info(
                "Vote updated after a concurrent create: %s by user %s on %s %s",
                vote.id,
                user_id,
                entity_type.value,
                entity_id,
            )
            return self._mutation_result(entity_type, entity_id, vote)
        logger.info("Vote created: %s by user %s on %s %s", vote.id, user_id, entity_type.value, entity_id)
        return self._mutation_result(entity_type, entity_id, vote)

    def remove_vote(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: UUID,
        logger: logging.Logger,
    ) -> VoteMutationResult | None:
        """Remove a vote from an entity.

        Returns the entity's tallies after the removal, or `None` when the user
        had no vote to remove, which is the case the route turns into a 404.
        """
        vote = self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)
        if vote is None:
            return None
        self.repos.votes.delete(vote.id)
        logger.info("Vote removed: %s by user %s on %s %s", vote.id, user_id, entity_type.value, entity_id)
        return self._mutation_result(entity_type, entity_id, None)

    def get_user_vote(self, entity_type: EntityType, entity_id: UUID, user_id: UUID) -> Vote | None:
        """Return this user's vote on the entity, or None."""
        return self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)

    def get_vote_summary(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: UUID | None = None,
    ) -> VoteSummary:
        """Vote summary for an entity; raises 404 if the entity doesn't exist."""
        self._get_entity_or_404(entity_type, entity_id)

        upvotes, downvotes = self.repos.votes.counts(entity_type.value, entity_id)
        user_vote = None
        if user_id:
            user_vote_obj = self.repos.votes.get_user_vote(entity_type.value, entity_id, user_id)
            user_vote = user_vote_obj.vote_type if user_vote_obj else None

        return VoteSummary(
            entity_id=entity_id,
            entity_type=entity_type.value,
            upvotes=upvotes,
            downvotes=downvotes,
            total_votes=upvotes + downvotes,
            vote_score=upvotes - downvotes,
            user_vote=user_vote,
        )

    def get_flagged_entities(
        self,
        entity_type: EntityType,
        limit: int = 50,
    ) -> list[FlaggedEntitySummary]:
        """Entities of one type that votes have flagged.

        An entity is flagged when it has at least five votes and a downvote ratio of 0.3 or more, or
        when it received three or more downvotes in the last seven days. Sorted by downvote ratio then
        recent downvotes, both descending.
        """
        now = datetime.now(UTC)
        recent_cutoff = now - FLAG_RECENT_WINDOW

        votes_by_entity: dict[UUID, list[Vote]] = {}
        for vote in self.repos.votes.all_of_type(entity_type.value):
            votes_by_entity.setdefault(vote.entity_id, []).append(vote)

        stats: list[tuple[UUID, int, int, int, float]] = []
        for entity_id, votes in votes_by_entity.items():
            total = len(votes)
            if total < FLAG_MIN_VOTES:
                continue
            downvotes = sum(1 for vote in votes if vote.vote_type == DOWNVOTE)
            upvotes = total - downvotes
            recent_downvotes = sum(
                1 for vote in votes if vote.vote_type == DOWNVOTE and _aware(vote.created_at) >= recent_cutoff
            )
            ratio = downvotes / total if total else 0.0
            if ratio >= FLAG_DOWNVOTE_RATIO or recent_downvotes >= FLAG_RECENT_DOWNVOTES:
                stats.append((entity_id, upvotes, downvotes, recent_downvotes, ratio))

        stats.sort(key=lambda row: (row[4], row[3]), reverse=True)
        stats = stats[:limit]

        ids = [row[0] for row in stats]
        entities = self._get_entities(entity_type, ids)
        reported = self.repos.reports.entities_with_reports(entity_type.value, ids)

        flagged: list[FlaggedEntitySummary] = []
        for entity_id, upvotes, downvotes, recent_downvotes, ratio in stats:
            entity = entities.get(entity_id)
            if entity is None:
                continue
            flagged.append(
                FlaggedEntitySummary(
                    entity_id=entity.id,
                    entity_type=entity_type.value,
                    entity_name=self._get_entity_name(entity),
                    entity_description=getattr(entity, "description", None),
                    upvotes=upvotes,
                    downvotes=downvotes,
                    total_votes=upvotes + downvotes,
                    vote_score=upvotes - downvotes,
                    downvote_ratio=ratio,
                    recent_downvotes=recent_downvotes,
                    has_reports=entity_id in reported,
                    created_at=entity.created_at,
                    flagged_at=now,
                )
            )
        return flagged

    def _mutation_result(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        vote: Vote | None,
    ) -> VoteMutationResult:
        """The tallies for an entity as of right now, wrapped with the vote.

        One extra query on the vote path, and it replaces two things rather than
        adding one. It replaces the `parts.update` that `_sync_part_net_votes`
        """
        upvotes, downvotes = self.repos.votes.counts(entity_type.value, entity_id)
        return VoteMutationResult(
            vote=VoteRead.model_validate(vote) if vote is not None else None,
            upvotes=upvotes,
            downvotes=downvotes,
            total_votes=upvotes + downvotes,
            vote_score=upvotes - downvotes,
        )

    def _get_entities(self, entity_type: EntityType, ids: list[Any]) -> dict[UUID, VotableEntity]:
        """Load votable entities of one type by id, skipping tombstoned parts."""
        if not ids:
            return {}
        if entity_type == EntityType.BUILD_LIST:
            return dict(self.repos.build_lists.get_many(ids))
        if entity_type == EntityType.CAR_GENERATION:
            return dict(self.repos.car_generations.get_many(ids))
        if entity_type == EntityType.PART:
            return dict(drop_tombstoned_values(self.repos.parts.get_many(ids)))
        msg = f"Unknown entity type: {entity_type}"
        raise ValueError(msg)

    def _get_entity_or_404(self, entity_type: EntityType, entity_id: UUID) -> VotableEntity:
        """Fetch the votable entity or raise 404."""
        entity = self._get_entities(entity_type, [entity_id]).get(entity_id)
        if entity is None:
            raise HTTPException(status_code=404, detail=f"{entity_type.value.title()} not found")
        return entity

    def _get_entity_name(self, entity: VotableEntity) -> str:
        """Get the display name for an entity."""
        if isinstance(entity, CarGeneration):
            from app.common.api.services.car_generation_service import CarGenerationService  # noqa: PLC0415

            read = CarGenerationService(self.repos).hydrate_one(entity)
            return (
                f"{read.car_make_name} {read.car_model_name} {read.generation_name} ({read.start_year}-{read.end_year})"
            )
        return str(entity.name)


def _aware(value: datetime) -> datetime:
    """Return the timestamp in UTC, assuming UTC when it is naive."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
