"""Global app settings endpoints.

Stores a single DynamoDB item with runtime-mutable toggles that apply to
every user (e.g. the premium-system kill switch that disables ads, gates,
"""

import logging

from fastapi import APIRouter

from app.common.api.dependencies.auth import CurrentAdminUser
from app.common.api.dependencies.repositories import RepositoriesDep
from app.common.api.utils.endpoint_decorators import standard_responses
from app.domains.users.schemas.app_settings import AppSettingsRead, AppSettingsUpdate

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "",
    responses=standard_responses(success_description="Current global app settings"),
)
async def get_app_settings(repos: RepositoriesDep) -> AppSettingsRead:
    """Public: current global app settings (used by the frontend to honor toggles)."""
    return AppSettingsRead.model_validate(repos.app_settings.get_or_create())


@router.put(
    "",
    responses=standard_responses(
        success_description="App settings updated",
        forbidden=True,
    ),
)
async def update_app_settings(
    update: AppSettingsUpdate,
    current_user: CurrentAdminUser,
    repos: RepositoriesDep,
) -> AppSettingsRead:
    """Admin-only: update global app settings. Only provided fields change."""
    data = update.model_dump(exclude_unset=True)
    current = repos.app_settings.update_settings(**data)
    logger.info("Admin %s updated app settings: %s", current_user.id, data)
    return AppSettingsRead.model_validate(current)
