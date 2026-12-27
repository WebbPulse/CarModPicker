"""Unified votes endpoint for all entity types."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.common.api.dependencies.auth import (
    CurrentAdminUser,
    CurrentUser,
    OptionalCurrentUser,
)
from app.common.api.dependencies.repositories import RepositoriesDep
from app.common.api.schemas.vote import (
    EntityType,
    FlaggedEntitySummary,
    VoteCreate,
    VoteMutationResult,
    VoteSummary,
)
from app.common.api.services.vote_service import VoteService
from app.common.api.utils.endpoint_decorators import standard_responses
from app.common.api.utils.response_patterns import ResponsePatterns

logger = logging.getLogger(__name__)

router = APIRouter()

vote_service = VoteService()


@router.get(
    "/count",
    responses=standard_responses(
        success_description="Count of votes",
    ),
)
async def count_votes(
    repos: RepositoriesDep,
) -> dict[str, int]:
    """Get total count of votes."""
    try:
        count = repos.votes.count()
        logger.info("Retrieved votes count: %s", count)
    except Exception:
        logger.exception("Error counting votes")
        raise
    else:
        return {"count": count}


@router.post(
    "/{entity_type}/{entity_id}",
    responses=standard_responses(
        success_description="Vote created/updated successfully, with the entity's tallies as of this write",
        validation_error=True,
        not_found=True,
        conflict=True,
    ),
)
async def vote_on_entity(
    entity_type: EntityType,
    entity_id: UUID,
    vote_data: VoteCreate,
    current_user: CurrentUser,
) -> VoteMutationResult:
    """Vote on an entity (car, build list, or global part).

    The response carries the entity's recomputed tallies alongside the vote.
    Split plan row 24 moved the `parts.net_votes` aggregate onto the `votes`
    """
    return vote_service.vote_on_entity(
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=current_user.id,
        vote_data=vote_data,
        logger=logger,
    )


@router.delete(
    "/{entity_type}/{entity_id}",
    responses=standard_responses(
        success_description="Vote removed successfully, with the entity's tallies after the removal",
        not_found=True,
    ),
)
async def remove_vote(
    entity_type: EntityType,
    entity_id: UUID,
    current_user: CurrentUser,
) -> VoteMutationResult:
    """Remove a vote from an entity.

    Returns the same shape the vote route does, with `vote` set to null because
    there is no vote left. A client removing a vote needs the new total for
    """
    result = vote_service.remove_vote(
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=current_user.id,
        logger=logger,
    )

    if result is None:
        ResponsePatterns.raise_not_found("Vote")
    return result


@router.get(
    "/{entity_type}/{entity_id}/summary",
    responses=standard_responses(
        success_description="Vote summary retrieved successfully",
        not_found=True,
    ),
)
async def get_vote_summary(
    entity_type: EntityType,
    entity_id: UUID,
    current_user: OptionalCurrentUser,
) -> VoteSummary:
    """Get vote summary for an entity (public endpoint, authentication optional)."""
    user_id = current_user.id if current_user else None
    return vote_service.get_vote_summary(
        entity_type=entity_type,
        entity_id=entity_id,
        user_id=user_id,
        logger=logger,
    )


@router.get(
    "/admin/flagged/{entity_type}",
    responses=standard_responses(
        success_description="Flagged entities retrieved successfully",
        unauthorized=True,
        forbidden=True,
    ),
)
async def get_flagged_entities(
    entity_type: EntityType,
    current_user: CurrentAdminUser,
    limit: Annotated[int, Query(ge=1, le=100, description="Maximum number of flagged entities to return")] = 50,
) -> list[FlaggedEntitySummary]:
    """Get flagged entities (those with high downvote ratios or reports). Admin only."""
    return vote_service.get_flagged_entities(
        entity_type=entity_type,
        limit=limit,
        logger=logger,
    )
