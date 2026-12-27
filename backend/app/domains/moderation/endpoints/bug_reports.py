"""Bug reports endpoint for handling bug reports."""

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.common.api.dependencies.auth import (
    CurrentAdminUser,
    OptionalCurrentUser,
)
from app.common.api.dependencies.repositories import RepositoriesDep
from app.common.api.schemas.bug_report import (
    BugReportCreate,
    BugReportRead,
    BugReportUpdate,
    BugReportWithDetails,
)
from app.common.api.utils.common_patterns import (
    PublicDeps,
    create_paginated_response,
)
from app.common.api.utils.endpoint_decorators import standard_responses
from app.common.api.utils.response_patterns import ResponsePatterns
from app.domains.moderation.services.bug_report_service import BugReportService

logger = logging.getLogger(__name__)

router = APIRouter()

bug_report_service = BugReportService()


@router.get(
    "/count",
    responses=standard_responses(
        success_description="Count of bug reports",
    ),
)
async def count_bug_reports(repos: RepositoriesDep) -> dict[str, int]:
    """Get total count of bug reports."""
    try:
        count = repos.bug_reports.count()
        logger.info("Retrieved bug reports count: %s", count)
    except Exception:
        logger.exception("Error counting bug reports")
        raise
    else:
        return {"count": count}


@router.post(
    "",
    responses=standard_responses(
        success_description="Bug report created successfully",
        validation_error=True,
    ),
)
async def create_bug_report(
    bug_report_data: BugReportCreate,
    current_user: OptionalCurrentUser,
) -> BugReportRead:
    """Create a new bug report. Can be created by authenticated or anonymous users."""
    user_id = current_user.id if current_user else None
    bug_report = bug_report_service.create_bug_report(
        bug_report_data=bug_report_data,
        user_id=user_id,
        logger=logger,
    )
    return BugReportRead.model_validate(bug_report)


@router.get(
    "/admin/list",
    responses=standard_responses(
        success_description="Bug reports retrieved successfully",
        unauthorized=True,
        forbidden=True,
    ),
)
async def list_bug_reports(
    deps: PublicDeps,  # noqa: ARG001
    current_user: CurrentAdminUser,  # noqa: ARG001
    status: Annotated[str | None, Query(description="Filter by status")] = None,
    priority: Annotated[str | None, Query(description="Filter by priority")] = None,
    skip: Annotated[int, Query(ge=0, description="Number of bug reports to skip")] = 0,
    limit: Annotated[int, Query(ge=1, le=1000, description="Maximum number of bug reports to return")] = 100,
) -> list[BugReportRead]:
    """List bug reports with optional filtering. Admin only."""

    return bug_report_service.get_bug_reports(
        status=status,
        priority=priority,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/admin/list-with-details",
    responses=standard_responses(
        success_description="Bug reports with details retrieved successfully",
        unauthorized=True,
        forbidden=True,
    ),
)
async def list_bug_reports_with_details(
    deps: PublicDeps,  # noqa: ARG001
    current_user: CurrentAdminUser,  # noqa: ARG001
    status: Annotated[str | None, Query(description="Filter by status")] = None,
    priority: Annotated[str | None, Query(description="Filter by priority")] = None,
    skip: Annotated[int, Query(ge=0, description="Number of bug reports to skip")] = 0,
    limit: Annotated[int, Query(ge=1, le=1000, description="Maximum number of bug reports to return")] = 100,
) -> dict[str, Any]:
    """List bug reports with detailed information. Admin only."""

    bug_reports, total_count = bug_report_service.get_bug_reports_with_details(
        status=status,
        priority=priority,
        skip=skip,
        limit=limit,
    )

    return create_paginated_response(
        data=bug_reports,
        total=total_count,
        skip=skip,
        limit=limit,
    )


@router.put(
    "/{bug_report_id}",
    responses=standard_responses(
        success_description="Bug report updated successfully",
        validation_error=True,
        not_found=True,
        unauthorized=True,
        forbidden=True,
    ),
)
async def update_bug_report(
    bug_report_id: UUID,
    bug_report_update: BugReportUpdate,
    current_user: CurrentAdminUser,  # noqa: ARG001
) -> BugReportRead:
    """Update a bug report (typically for admin review). Admin only."""
    bug_report = bug_report_service.update_bug_report(
        bug_report_id=bug_report_id,
        bug_report_update=bug_report_update,
        logger=logger,
    )
    return BugReportRead.model_validate(bug_report)


@router.delete(
    "/{bug_report_id}",
    responses=standard_responses(
        success_description="Bug report deleted successfully",
        not_found=True,
        unauthorized=True,
        forbidden=True,
    ),
)
async def delete_bug_report(
    bug_report_id: UUID,
    current_user: CurrentAdminUser,  # noqa: ARG001
) -> dict[str, str]:
    """Delete a bug report (admin only)."""
    bug_report_service.delete_bug_report(
        bug_report_id=bug_report_id,
        logger=logger,
    )
    return {"message": "Bug report deleted successfully"}


@router.get(
    "/{bug_report_id}",
    responses=standard_responses(
        success_description="Bug report retrieved successfully",
        not_found=True,
        unauthorized=True,
        forbidden=True,
    ),
)
async def get_bug_report(
    bug_report_id: UUID,
    current_user: CurrentAdminUser,  # noqa: ARG001
) -> BugReportWithDetails:
    """Get a specific bug report with details. Admin only."""
    bug_report = bug_report_service.get_bug_report_by_id(
        bug_report_id=bug_report_id,
    )

    if not bug_report:
        ResponsePatterns.raise_not_found("Bug report", bug_report_id)

    return bug_report
