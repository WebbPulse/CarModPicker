"""Part manufacturers endpoint.

There is a single global manufacturer namespace, unique by case-insensitive
name. Manufacturers are created by the Chrome extension, the seed script,
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.common.api.dependencies.auth import CurrentUser
from app.common.api.dependencies.repositories import Repositories, RepositoriesDep
from app.common.api.schemas.pagination import CursorPage
from app.common.api.schemas.part import PartRead
from app.common.api.services.part_listing_service import (
    get_or_create_part_manufacturer_by_name,
)
from app.common.api.utils.authorization import (
    require_part_manufacturer_delete_permission,
    require_part_manufacturer_edit_permission,
)
from app.common.api.utils.cursor_pagination import (
    CursorParamsDep,
    page_from_repository,
)
from app.common.api.utils.endpoint_decorators import (
    crud_responses,
    pagination_responses,
    search_responses,
    standard_responses,
)
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.db.dynamo import search
from app.common.db.dynamo.catalog import PartManufacturer
from app.common.db.dynamo.users import UniqueAttributeTaken
from app.domains.catalog.schemas.part_manufacturer import (
    PartManufacturerAdminUpdate,
    PartManufacturerCreate,
    PartManufacturerResponse,
)

router = APIRouter()


def _get_part_manufacturer_or_404(repos: Repositories, part_manufacturer_id: UUID) -> PartManufacturer:
    """Return the part manufacturer or raise 404."""
    pm = repos.part_manufacturers.get(str(part_manufacturer_id))
    if pm is None:
        ResponsePatterns.raise_not_found("Part Manufacturer")
    return pm


@router.get(
    "/count",
    responses={200: {"description": "Part manufacturer count retrieved successfully"}},
)
async def count_part_manufacturers(repos: RepositoriesDep) -> dict[str, int]:
    """Return the total number of part manufacturers."""
    return {"count": repos.part_manufacturers.count()}


@router.get("")
async def get_part_manufacturers(
    repos: RepositoriesDep,
    active_only: Annotated[bool, Query(description="Only return active part manufacturers")] = True,
) -> list[PartManufacturerResponse]:
    """List part manufacturers."""
    manufacturers = repos.part_manufacturers.list_sorted(active_only=active_only)
    return [PartManufacturerResponse.model_validate(pm) for pm in manufacturers]


@router.get(
    "/search",
    responses=search_responses("part manufacturer", allow_public_read=True),
)
async def search_part_manufacturers(
    params: CursorParamsDep,
    repos: RepositoriesDep,
    q: Annotated[str, Query(description="Search term for part manufacturer name or description")],
) -> CursorPage[PartManufacturerResponse]:
    """Search part manufacturers by name or description."""
    term = search.normalize_term(q)
    matches = search.scan_matching(repos.part_manufacturers, lambda pm: search.contains(term, pm.name, pm.description))
    return search.paginate(
        matches.items,
        limit=params.limit,
        cursor=params.cursor,
        sort_key=lambda pm: search.text_key(pm.name),
        transform=PartManufacturerResponse.model_validate,
        truncated=matches.truncated,
    )


@router.get("/{part_manufacturer_id}")
async def get_part_manufacturer(
    part_manufacturer_id: UUID,
    repos: RepositoriesDep,
) -> PartManufacturerResponse:
    """Get a manufacturer by id."""
    return PartManufacturerResponse.model_validate(_get_part_manufacturer_or_404(repos, part_manufacturer_id))


@router.get(
    "/{part_manufacturer_id}/parts",
    responses=pagination_responses("part", allow_public_read=True),
)
async def get_parts_by_part_manufacturer(
    part_manufacturer_id: UUID,
    params: CursorParamsDep,
    repos: RepositoriesDep,
) -> CursorPage[PartRead]:
    """All parts that reference this manufacturer."""
    _get_part_manufacturer_or_404(repos, part_manufacturer_id)
    page = repos.parts.page_by_manufacturer(part_manufacturer_id, limit=params.limit, cursor=params.cursor)
    return page_from_repository(page, PartRead.model_validate, request_cursor=params.cursor)


@router.post(
    "",
    responses=crud_responses("part manufacturer", "create"),
)
async def create_part_manufacturer(
    part_manufacturer: PartManufacturerCreate,
    current_user: CurrentUser,  # noqa: ARG001
    repos: RepositoriesDep,
) -> PartManufacturerResponse:
    """Create a manufacturer.

    Dedupes by case-insensitive name (and canonical key) so the same brand
    isn't minted twice — an existing match is returned instead.
    """
    name = part_manufacturer.name.strip() if part_manufacturer.name else ""
    if not name:
        ResponsePatterns.raise_bad_request("Part manufacturer name is required", "PART_MANUFACTURER_NAME_REQUIRED")

    pm = get_or_create_part_manufacturer_by_name(name)

    if pm is None:
        ResponsePatterns.raise_bad_request("Part manufacturer name is required", "PART_MANUFACTURER_NAME_REQUIRED")

    if part_manufacturer.description and not pm.description:
        pm = repos.part_manufacturers.update_unique(pm, description=part_manufacturer.description)
    return PartManufacturerResponse.model_validate(pm)


@router.put(
    "/{part_manufacturer_id}",
    responses=crud_responses("part manufacturer", "update"),
)
async def update_part_manufacturer(
    part_manufacturer_id: UUID,
    part_manufacturer: PartManufacturerAdminUpdate,
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> PartManufacturerResponse:
    """Update a manufacturer (admin/superuser only)."""
    db_pm = _get_part_manufacturer_or_404(repos, part_manufacturer_id)
    require_part_manufacturer_edit_permission(current_user, db_pm)

    update_data = part_manufacturer.model_dump(exclude_unset=True)

    new_name = update_data.get("name")
    if new_name and new_name != db_pm.name:
        conflict = repos.part_manufacturers.get_by_name(new_name)
        if conflict is not None and conflict.id != db_pm.id:
            ResponsePatterns.raise_conflict(
                "Part manufacturer with this name already exists", "PART_MANUFACTURER_EXISTS"
            )

    try:
        updated = repos.part_manufacturers.update_unique(db_pm, **update_data)
    except UniqueAttributeTaken:
        ResponsePatterns.raise_conflict("Part manufacturer with this name already exists", "PART_MANUFACTURER_EXISTS")
        raise
    return PartManufacturerResponse.model_validate(updated)


@router.delete(
    "/{part_manufacturer_id}",
    responses=crud_responses("part manufacturer", "delete"),
)
async def delete_part_manufacturer(
    part_manufacturer_id: UUID,
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> PartManufacturerResponse:
    """Delete a manufacturer (admin/superuser only).

    Cannot delete if any Part still references it.
    """
    db_pm = _get_part_manufacturer_or_404(repos, part_manufacturer_id)
    require_part_manufacturer_delete_permission(current_user, db_pm)

    parts_count = repos.parts.count_by_manufacturer(part_manufacturer_id)
    if parts_count > 0:
        ResponsePatterns.raise_conflict(
            f"Cannot delete part manufacturer that has {parts_count} associated parts",
            "PART_MANUFACTURER_IN_USE",
        )

    pm_response = PartManufacturerResponse.model_validate(db_pm)
    repos.part_manufacturers.delete_unique(db_pm)
    return pm_response


@router.get(
    "/{part_manufacturer_id}/parts-count",
    responses=standard_responses(
        success_description="Part manufacturer parts count retrieved successfully",
        not_found=True,
    ),
)
async def get_part_manufacturer_parts_count(
    part_manufacturer_id: UUID,
    repos: RepositoriesDep,
) -> dict[str, int]:
    """Count of parts referencing this manufacturer (no UGC/curated filter)."""
    _get_part_manufacturer_or_404(repos, part_manufacturer_id)
    return {"parts_count": repos.parts.count_by_manufacturer(part_manufacturer_id)}


@router.get(
    "/counts/by-source",
    responses=standard_responses(success_description="Total part manufacturer count"),
)
async def get_part_manufacturer_counts_by_source(
    repos: RepositoriesDep,
) -> dict[str, int]:
    """Total manufacturer count for the admin dashboard."""
    return {"total": repos.part_manufacturers.count()}
