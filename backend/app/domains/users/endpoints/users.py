"""User profile routes: reads, updates and deletion. Passwords live in identity."""

import logging
from typing import Annotated, Any, Union
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status

from app.common.api.dependencies.auth import (
    CurrentAdminUser,
    CurrentUser,
    OptionalCurrentUser,
)
from app.common.api.dependencies.repositories import Repositories, RepositoriesDep
from app.common.api.schemas.pagination import CursorPage
from app.common.api.schemas.user import (
    AdminUserUpdate,
    PublicUserRead,
    UserRead,
    UserUpdate,
)
from app.common.api.services.storage_service import storage_service
from app.common.api.utils.cursor_pagination import CursorParams, CursorParamsDep, paginate_in_memory
from app.common.api.utils.endpoint_decorators import crud_responses
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.core.config import settings
from app.common.db.dynamo.models import utc_now
from app.common.db.dynamo.users import EMAIL, UniqueAttributeTaken
from app.common.db.dynamo.users import User as DBUser
from app.domains.users.services.user_service import UserService, user_read, user_reads

logger = logging.getLogger(__name__)

router = APIRouter()

user_service = UserService()


def _raise_duplicate(error: UniqueAttributeTaken) -> None:
    """Raise the 409 matching whichever unique attribute was already taken."""
    if error.attribute == EMAIL:
        ResponsePatterns.raise_conflict("Email already registered", "EMAIL_EXISTS")
    ResponsePatterns.raise_conflict("Username already registered", "USERNAME_EXISTS")


def _delete_user_everywhere(repos: Repositories, user: DBUser) -> None:
    """Mark a user deleted and cascade the removal to everything referencing them."""
    repos.users.update(str(user.id), deleted=True, deleted_at=utc_now())

    repos.users.delete_user(user)


def _full_user_page(users: list[DBUser], params: CursorParams, repos: Repositories) -> CursorPage[UserRead]:
    """Return one page of users as full reads, building reads for that page only.

    Args:
        users: Every matching user.
        params: The requested page size and cursor.
        repos: The repository bundle.

    Returns:
        The page, with OAuth links and TOTP status read for its users alone.
    """
    page = paginate_in_memory(
        users,
        limit=params.limit,
        cursor=params.cursor,
        sort_key=lambda user: user.username.lower(),
        item_id=lambda user: str(user.id),
        transform=lambda user: user,
    )
    return CursorPage[UserRead](
        items=user_reads(page.items, repos), next_cursor=page.next_cursor, has_next=page.has_next
    )


def _user_page(
    users: list[DBUser], params: CursorParams, repos: Repositories, full: bool
) -> CursorPage[Union[UserRead, PublicUserRead]]:
    """Return one page of users, as full or public reads."""
    if full:
        full_page = _full_user_page(users, params, repos)
        return CursorPage[Union[UserRead, PublicUserRead]](
            items=list(full_page.items), next_cursor=full_page.next_cursor, has_next=full_page.has_next
        )
    return paginate_in_memory(
        users,
        limit=params.limit,
        cursor=params.cursor,
        sort_key=lambda user: user.username.lower(),
        item_id=lambda user: str(user.id),
        transform=PublicUserRead.model_validate,
    )


@router.get("/me")
async def read_users_me_route(
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> UserRead:
    """Fetch the current logged in user."""
    return user_read(current_user, repos)


@router.get(
    "/count",
    responses={
        200: {"description": "Count of users"},
    },
)
async def count_users() -> dict[str, int]:
    """Get total count of users."""
    try:
        count = user_service.count_all(logger=logger)
    except Exception:
        logger.exception("Error counting users")
        raise
    else:
        return {"count": count}


@router.post("/me/profile-picture")
async def upload_profile_picture(
    current_user: CurrentUser,
    repos: RepositoriesDep,
    file: Annotated[UploadFile, File()],
) -> UserRead:
    """Upload a profile picture for the current user.

    This endpoint uploads the image to storage and automatically updates
    the user's image_urls field. If the user already has a profile picture,
    """
    try:
        file_key = storage_service.upload_image(
            file=file,
            entity_type="user",
            user_id=current_user.id,
            entity_id=current_user.id,
            force_square=True,
        )

        old_key = (current_user.image_urls or [None])[0]
        if old_key:
            try:
                storage_service.delete_owned_image(old_key, current_user.id)
                logger.info("Deleted old profile picture for user %s: %s", current_user.id, old_key)
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to delete old profile picture for user %s: %s", current_user.id, e)

        updated = repos.users.update(current_user.id, image_urls=[file_key])

        logger.info("User %s uploaded new profile picture: %s", current_user.id, file_key)
        return user_read(updated, repos)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error during profile picture upload")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during profile picture upload",
        ) from e


@router.delete("/me/profile-picture")
async def delete_profile_picture(
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> UserRead:
    """Delete the current user's profile picture.

    This endpoint removes the profile picture from storage and clears
    the user's image_urls field.
    """
    old_file_key = (current_user.image_urls or [None])[0]
    if not old_file_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No profile picture found to delete",
        )

    try:
        storage_service.delete_owned_image(old_file_key, current_user.id)
        updated = repos.users.update(current_user.id, image_urls=None)

        logger.info("User %s deleted profile picture: %s", current_user.id, old_file_key)
        return user_read(updated, repos)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error during profile picture deletion")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during profile picture deletion",
        ) from e


@router.get(
    "/{user_id}",
    responses={
        404: {"description": "User not found"},
    },
)
async def get_user(
    user_id: UUID,
    repos: RepositoriesDep,
    current_user: OptionalCurrentUser,
) -> Union[UserRead, PublicUserRead]:
    """Get a user by ID.

    Returns full UserRead (with email_verified and totp_enabled) if:
    """
    db_user = repos.users.get(user_id)
    if not db_user:
        ResponsePatterns.raise_not_found("User", user_id)

    if current_user is not None and (current_user.id == user_id or current_user.is_admin or current_user.is_superuser):
        assert current_user is not None
        logger.info("User %s retrieved full user data for user %s", current_user.id, user_id)
        return user_read(db_user, repos)
    else:
        user_id_str = "anonymous" if current_user is None else str(current_user.id)
        logger.info("User %s retrieved public user data for user %s", user_id_str, user_id)
        return PublicUserRead.model_validate(db_user)


@router.get(
    "",
    responses={
        200: {"description": "List of users retrieved successfully"},
    },
)
async def list_users(
    params: CursorParamsDep,
    repos: RepositoriesDep,
    current_user: OptionalCurrentUser,
    search: Annotated[str | None, Query(description="Search in usernames, and in emails for admins")] = None,
) -> CursorPage[Union[UserRead, PublicUserRead]]:
    """List users with pagination and search.

    Admins and superusers get full UserRead items and a search that also matches
    emails; everyone else gets PublicUserRead items matched on username only.
    """
    can_see_sensitive_fields = current_user is not None and (current_user.is_admin or current_user.is_superuser)
    users = user_service.get_all_users(search=search, logger=logger, include_email=can_see_sensitive_fields)

    page = _user_page(users, params, repos, full=can_see_sensitive_fields)

    if can_see_sensitive_fields:
        assert current_user is not None
        logger.info("Admin/superuser %s retrieved %s users with full data", current_user.id, len(page.items))
    else:
        user_id_str = "anonymous" if current_user is None else str(current_user.id)
        logger.info("User %s retrieved %s users with public data", user_id_str, len(page.items))
    return page


@router.put(
    "/{user_id}",
    responses=crud_responses("user", "update"),
)
async def update_user(
    user_id: UUID,
    user: UserUpdate,
    repos: RepositoriesDep,
    current_user: CurrentUser,
) -> UserRead:
    """Update a user profile the caller is allowed to modify."""
    db_user = repos.users.get(user_id)

    if not db_user:
        logger.warning("Attempt to update non-existent user %s.", user_id)
        ResponsePatterns.raise_not_found("User", user_id)

    if db_user.id != current_user.id:
        logger.warning("User %s attempt to update user %s without authorization.", current_user.id, user_id)
        ResponsePatterns.raise_forbidden("Not authorized to update this user")

    update_data = user.model_dump(exclude_unset=True)
    storage_service.assert_file_keys_attachable(
        update_data.get("image_urls") or [], current_user.id, already_attached=db_user.image_urls or []
    )
    username_changed = False
    session_expire_minutes_changed = False
    changes: dict[str, Any] = {}

    if (
        "username" in update_data
        and update_data["username"] is not None
        and update_data["username"] != db_user.username
    ):
        username_changed = True

    if "session_expire_minutes" in update_data:
        val = update_data["session_expire_minutes"]
        if val is None:
            if db_user.session_expire_minutes is not None:
                session_expire_minutes_changed = True
            changes["session_expire_minutes"] = None
        else:
            clamped = max(
                settings.ACCESS_TOKEN_EXPIRE_MINUTES_MIN,
                min(settings.ACCESS_TOKEN_EXPIRE_MINUTES_MAX, val),
            )
            if clamped != db_user.session_expire_minutes:
                session_expire_minutes_changed = True
            changes["session_expire_minutes"] = clamped
        del update_data["session_expire_minutes"]

    for field, value in update_data.items():
        if field == "username" and value is None:
            continue
        changes[field] = value

    try:
        db_user = repos.users.update_user(user_id, **changes) if changes else db_user
        logger.info("User %s updated successfully by user %s.", user_id, current_user.id)

        if username_changed:
            logger.info("Username for user %s changed to '%s'.", user_id, db_user.username)
        if session_expire_minutes_changed:
            logger.info("Session expiry preference updated for user %s.", user_id)

    except UniqueAttributeTaken as e:
        logger.warning("Duplicate %s during user update for user %s", e.attribute, user_id)
        _raise_duplicate(e)
    return user_read(db_user, repos)


@router.delete(
    "/{user_id}",
    responses=crud_responses("user", "delete"),
)
async def delete_user(
    user_id: UUID,
    repos: RepositoriesDep,
    current_user: CurrentUser,
) -> UserRead:
    """Delete a user account. Users can only delete their own account."""
    if user_id != current_user.id:
        logger.warning("User %s attempted to delete user %s without authorization.", current_user.id, user_id)
        ResponsePatterns.raise_forbidden("Not authorized to delete this user")

    db_user = repos.users.get(user_id)
    if not db_user:
        ResponsePatterns.raise_not_found("User", user_id)

    deleted_user_data = user_read(db_user, repos)

    _delete_user_everywhere(repos, db_user)
    logger.info("User %s deleted their own account", current_user.id)
    return deleted_user_data


@router.get(
    "/admin/users",
    responses=crud_responses("user", "list", allow_public_read=False),
)
async def get_all_users(
    params: CursorParamsDep,
    repos: RepositoriesDep,
    current_user: CurrentAdminUser,
    search: Annotated[str | None, Query(description="Search in usernames and emails")] = None,
) -> CursorPage[UserRead]:
    """Get all users (admin only) with pagination and search."""
    users = user_service.get_all_users(search=search, logger=logger, include_email=True)
    page = _full_user_page(users, params, repos)

    logger.info(
        "Admin %s retrieved %s users (total: %s)%s",
        current_user.id,
        len(page.items),
        len(users),
        f" with search: '{search}'" if search else "",
    )
    return page


@router.put(
    "/admin/users/{user_id}",
    responses=crud_responses("user", "update"),
)
async def admin_update_user(
    user_id: UUID,
    user_update: AdminUserUpdate,
    repos: RepositoriesDep,
    current_user: CurrentAdminUser,
) -> UserRead:
    """Update a user with admin privileges (admin only)."""
    db_user = repos.users.get(user_id)
    if db_user is None:
        ResponsePatterns.raise_not_found("User", user_id)

    if user_id == current_user.id and user_update.is_admin is False:
        ResponsePatterns.raise_bad_request("Cannot remove your own admin privileges")

    update_data = user_update.model_dump(exclude_unset=True)

    for key in ("username", "email"):
        if key in update_data and update_data[key] is None:
            del update_data[key]

    if (
        "email" in update_data
        and update_data["email"].lower() != db_user.email.lower()
        and "email_verified" not in update_data
    ):
        update_data["email_verified"] = False

    try:
        updated = repos.users.update_user(user_id, **update_data) if update_data else db_user
        logger.info("Admin %s updated user %s", current_user.id, user_id)
        return user_read(updated, repos)
    except UniqueAttributeTaken as e:
        logger.warning("Duplicate %s during admin user update", e.attribute)
        ResponsePatterns.raise_conflict("Username or email already exists", "USERNAME_EMAIL_EXISTS")


@router.delete(
    "/admin/users/{user_id}",
    responses=crud_responses("user", "delete"),
)
async def admin_delete_user(
    user_id: UUID,
    repos: RepositoriesDep,
    current_user: CurrentAdminUser,
) -> UserRead:
    """Delete a user with admin privileges (admin only)."""
    if user_id == current_user.id:
        ResponsePatterns.raise_bad_request("Cannot delete your own account")

    db_user = repos.users.get(user_id)
    if db_user is None:
        ResponsePatterns.raise_not_found("User", user_id)

    deleted_user_data = user_read(db_user, repos)

    _delete_user_everywhere(repos, db_user)
    logger.info("Admin %s deleted user %s", current_user.id, user_id)
    return deleted_user_data
