"""Car generations endpoint - read-only.

Car generations are hardcoded in car_generations_data.py and seeded into the
database on startup. The backend source code is the source of truth; no create/update/delete.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.common.api.dependencies.repositories import RepositoriesDep
from app.common.api.schemas.car_generation import CarGenerationCreate, CarGenerationRead, CarGenerationUpdate
from app.common.api.schemas.pagination import CursorPage
from app.common.api.services.car_generation_service import CarGenerationService
from app.common.api.utils.base_dynamo_endpoint_router import BaseDynamoEndpointRouter
from app.common.api.utils.common_patterns import (
    PublicDeps,
)
from app.common.api.utils.cursor_pagination import CursorParamsDep
from app.common.api.utils.endpoint_decorators import (
    pagination_responses,
    search_responses,
    standard_responses,
)

router = APIRouter()
car_generation_service = CarGenerationService()


@router.get(
    "/search",
    responses=search_responses("car_generation", allow_public_read=True),
)
async def search_car_generations(
    page: CursorParamsDep,
    deps: PublicDeps,
    q: Annotated[str, Query(description="Search term for car make or model")],
) -> CursorPage[CarGenerationRead]:
    """Search car generations by make or model with pagination."""
    logger = deps["logger"]
    return car_generation_service.search_car_generations(q, limit=page.limit, cursor=page.cursor, logger=logger)


@router.get(
    "/car-makes/count",
    responses=standard_responses(success_description="CarMake count retrieved successfully"),
)
async def count_car_makes(
    deps: PublicDeps,
    repos: RepositoriesDep,
) -> dict:
    """Get total count of CarMake entities (e.g. Honda, Toyota)."""
    logger = deps["logger"]
    count = repos.car_makes.count()
    logger.info("Retrieved car_makes count: %s", count)
    return {"count": count}


@router.get(
    "/car-models/count",
    responses=standard_responses(success_description="CarModel count retrieved successfully"),
)
async def count_car_models(
    deps: PublicDeps,
    repos: RepositoriesDep,
) -> dict:
    """Get total count of CarModel entities (e.g. Civic, Camry under a CarMake)."""
    logger = deps["logger"]
    count = repos.car_models.count()
    logger.info("Retrieved car_models count: %s", count)
    return {"count": count}


@router.get(
    "/car-makes/{car_make_name}/car-models/{car_model_name}",
    responses=pagination_responses("car_generation", allow_public_read=True),
)
async def get_car_generations_by_car_make_model(
    car_make_name: str,
    car_model_name: str,
    page: CursorParamsDep,
    deps: PublicDeps,
) -> CursorPage[CarGenerationRead]:
    """Get car generations by car make and model with pagination."""
    logger = deps["logger"]
    return car_generation_service.get_car_generations_by_make_model(
        car_make_name, car_model_name, limit=page.limit, cursor=page.cursor, logger=logger
    )


@router.get(
    "/car-makes/{car_make_name}",
    responses=pagination_responses("car_generation", allow_public_read=True),
)
async def get_car_generations_by_car_make(
    car_make_name: str,
    page: CursorParamsDep,
    deps: PublicDeps,
) -> CursorPage[CarGenerationRead]:
    """Get car generations by car make with pagination."""
    logger = deps["logger"]
    return car_generation_service.get_car_generations_by_make_model(
        car_make_name, limit=page.limit, cursor=page.cursor, logger=logger
    )


@router.get(
    "/stats/car-makes",
    responses=standard_responses(success_description="Car make statistics retrieved successfully"),
)
async def get_car_make_stats(
    deps: PublicDeps,
) -> dict[str, int]:
    """Get statistics of car generations by car make."""
    logger = deps["logger"]
    result = car_generation_service.count_by_make()
    logger.info("Retrieved car_make statistics: %s car_makes", len(result))
    return result


@router.get(
    "/by-ids",
    responses=standard_responses(success_description="Car generations retrieved successfully"),
)
async def get_car_generations_by_ids(
    deps: PublicDeps,
    ids: Annotated[list[UUID], Query(description="Car generation IDs to fetch")],
) -> list[CarGenerationRead]:
    """Batch-fetch car generations by a list of IDs."""
    logger = deps["logger"]
    return car_generation_service.get_by_ids(ids, logger=logger)


base_router = BaseDynamoEndpointRouter(
    service=car_generation_service,
    router=router,
    entity_name="car_generation",
    allow_public_read=True,
    disable_endpoints=["create", "update", "delete"],
    create_schema=CarGenerationCreate,
    read_schema=CarGenerationRead,
    update_schema=CarGenerationUpdate,
    serialize=car_generation_service.hydrate_one,
    serialize_many=car_generation_service.hydrate,
)
