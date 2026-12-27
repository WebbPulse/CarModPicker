"""Registers the standard CRUD routes for a DynamoDB backed entity."""

from collections.abc import Callable, Sequence
from typing import Any, TypeVar
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel as PydanticModel
from webbpulse.listing import ListTotal

from app.common.api.dependencies.auth import CurrentUser
from app.common.api.protocols import HasModelDump
from app.common.api.schemas.pagination import CursorPage
from app.common.api.services.base_dynamo_crud_service import BaseDynamoCRUDService
from app.common.api.utils.cursor_pagination import CursorParamsDep
from app.common.db.dynamo.models import DynamoModel

TModel = TypeVar("TModel", bound=DynamoModel)
CreateSchema = TypeVar("CreateSchema", bound=HasModelDump)
ReadSchema = TypeVar("ReadSchema", bound=PydanticModel)
UpdateSchema = TypeVar("UpdateSchema", bound=HasModelDump)


class BaseDynamoEndpointRouter[
    TModel: DynamoModel,
    CreateSchema: HasModelDump,
    ReadSchema: PydanticModel,
    UpdateSchema: HasModelDump,
]:
    """Registers count, create, read, list, update and delete routes on a router."""

    def __init__(
        self,
        service: BaseDynamoCRUDService[TModel, CreateSchema, UpdateSchema],
        router: APIRouter,
        entity_name: str,
        *,
        read_schema: type[ReadSchema],
        create_schema: type[CreateSchema] | None = None,
        update_schema: type[UpdateSchema] | None = None,
        allow_public_read: bool = False,
        additional_create_data: dict[str, Any] | None = None,
        disable_endpoints: list[str] | None = None,
        serialize: Callable[[TModel], Any] | None = None,
        serialize_many: Callable[[Sequence[TModel]], list[Any]] | None = None,
    ) -> None:
        """Configure the schemas and options, then register the routes."""
        self.service = service
        self.router = router
        self.entity_name = entity_name
        self.allow_public_read = allow_public_read
        self.additional_create_data = additional_create_data or {}
        self.disabled = set(disable_endpoints or [])
        self._read_schema = read_schema
        self._create_schema = create_schema
        self._update_schema = update_schema
        self._serialize = serialize or read_schema.model_validate
        self._serialize_many = serialize_many or (lambda entities: [self._serialize(e) for e in entities])
        self._register_common_endpoints()

    def _register_common_endpoints(self) -> None:
        """Register every CRUD route that is not disabled."""
        entity_name = self.entity_name
        read_schema = self._read_schema
        create_schema = self._create_schema
        update_schema = self._update_schema

        if "count" not in self.disabled:

            @self.router.get(
                "/count",
                response_model=dict[str, int],
                responses={200: {"description": f"{entity_name.title()} count retrieved successfully"}},
            )
            async def count_entities() -> dict[str, int]:
                """Return the total number of entities."""
                return {"count": self.service.count()}

        if "create" not in self.disabled and create_schema is not None:

            @self.router.post(
                "",
                response_model=read_schema,
                responses={
                    400: {"description": "Bad request"},
                    403: {"description": "Not authorized"},
                    409: {"description": f"{entity_name.title()} already exists"},
                },
            )
            async def create_entity(
                data: create_schema,  # type: ignore[valid-type]
                current_user: CurrentUser,
            ) -> Any:
                """Create an entity owned by the caller."""
                entity = self.service.create(data, current_user, self.additional_create_data)
                return self._serialize(entity)

        if "get" not in self.disabled:
            if self.allow_public_read:

                @self.router.get(
                    "/{entity_id}",
                    response_model=read_schema,
                    responses={404: {"description": f"{entity_name.title()} not found"}},
                )
                async def read_entity_public(entity_id: UUID) -> Any:
                    """Return one entity without requiring authentication."""
                    return self._serialize(self.service.get_by_id(entity_id, allow_public=True))

            else:

                @self.router.get(
                    "/{entity_id}",
                    response_model=read_schema,
                    responses={
                        403: {"description": "Not authorized"},
                        404: {"description": f"{entity_name.title()} not found"},
                    },
                )
                async def read_entity(
                    entity_id: UUID,
                    current_user: CurrentUser,
                ) -> Any:
                    """Return one entity the caller is allowed to read."""
                    return self._serialize(self.service.get_by_id(entity_id, current_user=current_user))

        if "list" not in self.disabled:

            @self.router.get(
                "",
                response_model=CursorPage[read_schema],
                responses={200: {"description": f"{entity_name.title()} page retrieved successfully"}},
            )
            async def list_entities(
                params: CursorParamsDep,
            ) -> Any:
                """Return one page of entities."""
                page = self.service.list_page(limit=params.limit, cursor=params.cursor)
                return CursorPage[Any].build(
                    self._serialize_many(page.items),
                    request_cursor=params.cursor,
                    next_cursor=page.next_cursor,
                    total=lambda: ListTotal.from_loaded(len(page.items), has_more=page.next_cursor is not None),
                )

        if "update" not in self.disabled and update_schema is not None:

            @self.router.put(
                "/{entity_id}",
                response_model=read_schema,
                responses={
                    403: {"description": "Not authorized"},
                    404: {"description": f"{entity_name.title()} not found"},
                },
            )
            async def update_entity(
                entity_id: UUID,
                data: update_schema,  # type: ignore[valid-type]
                current_user: CurrentUser,
            ) -> Any:
                """Update an entity the caller is allowed to modify."""
                return self._serialize(self.service.update(entity_id, data, current_user))

        if "delete" not in self.disabled:

            @self.router.delete(
                "/{entity_id}",
                response_model=read_schema,
                responses={
                    403: {"description": "Not authorized"},
                    404: {"description": f"{entity_name.title()} not found"},
                },
            )
            async def delete_entity(
                entity_id: UUID,
                current_user: CurrentUser,
            ) -> Any:
                """Delete an entity the caller is allowed to modify."""
                return self._serialize(self.service.delete(entity_id, current_user))
