"""Search endpoint that searches across multiple entity types.

This endpoint provides unified search functionality across:
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.common.api.dependencies.repositories import RepositoriesDep
from app.common.api.schemas.build_list import BuildListRead
from app.common.api.schemas.pagination import CursorPage
from app.common.api.schemas.part import PartRead
from app.common.api.schemas.user import PublicUserRead
from app.common.api.services.car_generation_service import CarGenerationService
from app.common.api.services.part_service import PartService
from app.common.api.utils.common_patterns import (
    PublicDeps,
)
from app.common.api.utils.cursor_pagination import paginate_in_memory
from app.common.api.utils.endpoint_decorators import search_responses
from app.common.db.dynamo import search

router = APIRouter()


@router.get(
    "",
    responses=search_responses("entities", allow_public_read=True),
)
async def search_all(
    deps: PublicDeps,
    repos: RepositoriesDep,
    q: Annotated[str, Query(description="Search term to search across all entities")],
    limit: Annotated[int, Query(ge=1, le=100, description="Maximum number of results to return per category")] = 20,
    build_lists_cursor: Annotated[
        str | None, Query(description="Opaque cursor for the next page of build list results")
    ] = None,
    users_cursor: Annotated[str | None, Query(description="Opaque cursor for the next page of user results")] = None,
    parts_cursor: Annotated[str | None, Query(description="Opaque cursor for the next page of part results")] = None,
) -> dict[str, Any]:
    """Search across build lists, user profiles, and global parts.

    Returns results separated by entity type, each as a cursor page.
    """
    logger = deps["logger"]

    if not q or not q.strip():
        logger.warning("Empty search query provided")
        return {
            "build_lists": CursorPage[BuildListRead](items=[]),
            "users": CursorPage[PublicUserRead](items=[]),
            "parts": CursorPage[PartRead](items=[]),
            "query": q or "",
        }

    search_term = q.strip()

    matching_car_ids = [
        gen.id for gen in CarGenerationService(repos).matching_generations(search_term, include_years=True)
    ]
    term = search.normalize_term(search_term)
    matching_car_id_set = set(matching_car_ids)
    build_lists = search.scan_matching(
        repos.build_lists,
        lambda bl: search.contains(term, bl.name, bl.description) or bl.car_id in matching_car_id_set,
    )
    build_list_page = paginate_in_memory(
        build_lists,
        limit=limit,
        cursor=build_lists_cursor,
        sort_key=lambda bl: bl.name.lower(),
        item_id=lambda bl: str(bl.id),
        transform=BuildListRead.model_validate,
    )

    matched_users = repos.users.search(search_term)
    user_page = paginate_in_memory(
        matched_users,
        limit=limit,
        cursor=users_cursor,
        sort_key=lambda user: user.username.lower(),
        item_id=lambda user: str(user.id),
        transform=PublicUserRead.model_validate,
    )

    part_page = PartService(repos).search_parts(search_term, limit=limit, cursor=parts_cursor)

    logger.info(
        "Search for '%s' returned %s/%s build lists, %s/%s users, and %s parts",
        search_term,
        len(build_list_page.items),
        len(build_lists),
        len(user_page.items),
        len(matched_users),
        len(part_page.items),
    )

    return {
        "build_lists": build_list_page,
        "users": user_page,
        "parts": part_page,
        "query": search_term,
    }
