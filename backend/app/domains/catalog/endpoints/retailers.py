"""Retailers endpoint for managing part retailers (stores/sites).

Public read; admin-only create/update/delete.
Authenticated users can get-or-create by domain (for scrapers).
"""

import re
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.common.api.dependencies.auth import CurrentAdminUser, CurrentUser
from app.common.api.dependencies.repositories import Repositories, RepositoriesDep
from app.common.api.schemas.retailer import RetailerCreate, RetailerRead, RetailerUpdate
from app.common.api.services.part_listing_service import get_or_create_retailer
from app.common.api.utils.endpoint_decorators import crud_responses
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.db.dynamo.catalog import Retailer
from app.common.db.dynamo.users import UniqueAttributeTaken

router = APIRouter()

_HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN_PATTERN = re.compile(rf"(?:{_HOST_LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})")
_MAX_DOMAIN_LENGTH = 253


def _get_retailer_or_404(repos: Repositories, retailer_id: UUID) -> Retailer:
    """Return the retailer or raise 404."""
    retailer = repos.retailers.get(str(retailer_id))
    if retailer is None:
        ResponsePatterns.raise_not_found("Retailer")
    assert retailer is not None
    return retailer


def _raise_domain_conflict(domain: str, existing: Retailer) -> None:
    """Raise a 409 naming the retailer that already holds the domain."""
    ResponsePatterns.raise_conflict(
        f"A retailer with domain '{domain}' already exists",
        "DUPLICATE_RETAILER_DOMAIN",
        details={"existing_retailer_id": str(existing.id)},
    )


def _check_domain_available(repos: Repositories, domain: str, *, exclude_id: UUID | None = None) -> None:
    """Raise a conflict when another retailer already owns the domain."""
    existing = repos.retailers.get_by_domain(domain.strip().lower())
    if existing is not None and existing.id != exclude_id:
        _raise_domain_conflict(domain, existing)


@router.get(
    "/count",
    responses={200: {"description": "Retailer count retrieved successfully"}},
)
async def count_retailers(repos: RepositoriesDep) -> dict[str, int]:
    """Return the total number of retailers."""
    return {"count": repos.retailers.count()}


@router.get("")
async def get_retailers(
    repos: RepositoriesDep,
    active_only: Annotated[bool, Query(description="Only return active retailers")] = True,
) -> list[RetailerRead]:
    """Get all retailers (optionally filtered to active only)."""
    return [RetailerRead.model_validate(r) for r in repos.retailers.list_sorted(active_only=active_only)]


class RetailerGetOrCreateRequest(BaseModel):
    """Request body for get-or-create retailer by domain (scraper use)."""

    domain: str = Field(..., description="Domain e.g. a90shop.com")
    name: str | None = Field(None, description="Display name; derived from domain if omitted")
    base_url: str | None = Field(None, description="Base URL e.g. https://www.a90shop.com")


@router.post(
    "/get-or-create",
)
async def get_or_create_retailer_by_domain(
    body: RetailerGetOrCreateRequest,
    current_user: CurrentUser,  # noqa: ARG001
) -> RetailerRead:
    """Get existing retailer by domain or create one.

    For use by scrapers when adding parts from a retailer not yet in the catalog. Any authenticated
    user.
    """
    domain = body.domain.strip().lower()
    if not domain:
        raise HTTPException(status_code=400, detail="Domain is required")

    if len(domain) > _MAX_DOMAIN_LENGTH or not _DOMAIN_PATTERN.fullmatch(domain):
        ResponsePatterns.raise_validation_error("Domain must be a host name such as a90shop.com.")
    base_url = _validated_base_url(body.base_url, domain)

    name = body.name.strip() if body.name else _domain_to_retailer_name(domain)
    try:
        retailer = get_or_create_retailer(name, domain=domain, base_url=base_url)
    except UniqueAttributeTaken:
        ResponsePatterns.raise_conflict("A retailer with this name already exists", "DUPLICATE_RETAILER_NAME")
    return RetailerRead.model_validate(retailer)


def _validated_base_url(base_url: str | None, domain: str) -> str | None:
    """Return a base URL that is https on the domain, or reject it.

    Args:
        base_url: The submitted base URL, possibly blank.
        domain: The normalized domain of the retailer being created.

    Returns:
        The stripped base URL, or None when none was given.

    Raises:
        HTTPException: 422 when the URL is not https on the domain or a subdomain of it.
    """
    if base_url is None or not base_url.strip():
        return None
    stripped = base_url.strip()
    try:
        parsed = urlsplit(stripped)
        host = parsed.hostname
        has_credentials = parsed.username is not None or parsed.password is not None
    except ValueError:
        ResponsePatterns.raise_validation_error("Base URL is not a valid URL.")
    bare_domain = domain.removeprefix("www.")
    on_domain = host is not None and (host == bare_domain or host.endswith(f".{bare_domain}"))
    if parsed.scheme.lower() != "https" or has_credentials or not on_domain:
        ResponsePatterns.raise_validation_error(f"Base URL must be an https URL on {bare_domain}.")
    return stripped


def _domain_to_retailer_name(domain: str) -> str:
    """Convert domain to display name: a90shop.com -> A90Shop."""
    parts = domain.replace("www.", "").split(".")
    base = parts[0] if parts else domain
    if not base:
        return domain
    return base.title()


@router.get("/{retailer_id}")
async def get_retailer(retailer_id: UUID, repos: RepositoriesDep) -> RetailerRead:
    """Get a retailer by ID."""
    return RetailerRead.model_validate(_get_retailer_or_404(repos, retailer_id))


@router.post(
    "",
    responses=crud_responses("retailer", "create"),
)
async def create_retailer(
    retailer: RetailerCreate,
    current_user: CurrentAdminUser,  # noqa: ARG001
    repos: RepositoriesDep,
) -> RetailerRead:
    """Create a new retailer (admin only)."""
    if retailer.domain:
        _check_domain_available(repos, retailer.domain)
    candidate = Retailer(**retailer.model_dump())
    try:
        created = repos.retailers.create_unique(candidate)
    except UniqueAttributeTaken as exc:
        if exc.attribute == "domain" and retailer.domain:
            existing = repos.retailers.get_by_domain(retailer.domain.strip().lower())
            if existing is not None:
                _raise_domain_conflict(retailer.domain, existing)
        ResponsePatterns.raise_conflict("A retailer with this name already exists", "DUPLICATE_RETAILER_NAME")
        raise
    return RetailerRead.model_validate(created)


@router.put(
    "/{retailer_id}",
    responses=crud_responses("retailer", "update"),
)
async def update_retailer(
    retailer_id: UUID,
    retailer: RetailerUpdate,
    current_user: CurrentAdminUser,  # noqa: ARG001
    repos: RepositoriesDep,
) -> RetailerRead:
    """Update a retailer (admin only)."""
    db_retailer = _get_retailer_or_404(repos, retailer_id)
    if retailer.domain is not None and retailer.domain != db_retailer.domain:
        _check_domain_available(repos, retailer.domain, exclude_id=db_retailer.id)
    update_data = retailer.model_dump(exclude_unset=True)
    try:
        updated = repos.retailers.update_unique(db_retailer, **update_data)
    except UniqueAttributeTaken as exc:
        if exc.attribute == "domain" and retailer.domain:
            existing = repos.retailers.get_by_domain(retailer.domain.strip().lower())
            if existing is not None:
                _raise_domain_conflict(retailer.domain, existing)
        ResponsePatterns.raise_conflict("A retailer with this name already exists", "DUPLICATE_RETAILER_NAME")
        raise
    return RetailerRead.model_validate(updated)


@router.delete(
    "/{retailer_id}",
    responses=crud_responses("retailer", "delete"),
)
async def delete_retailer(
    retailer_id: UUID,
    current_user: CurrentAdminUser,  # noqa: ARG001
    repos: RepositoriesDep,
) -> RetailerRead:
    """Delete a retailer (admin only)."""
    db_retailer = _get_retailer_or_404(repos, retailer_id)
    listings_count = repos.part_listings.count_by_retailer(retailer_id)
    if listings_count > 0:
        ResponsePatterns.raise_conflict(
            f"Cannot delete retailer that has {listings_count} part listing(s)",
            "RETAILER_IN_USE",
        )
    response_data = RetailerRead.model_validate(db_retailer)
    repos.retailers.delete_unique(db_retailer)
    return response_data
