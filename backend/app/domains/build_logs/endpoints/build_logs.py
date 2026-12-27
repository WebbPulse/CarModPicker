"""Build logs endpoint for forum-style build log threads.

Each build list automatically gets a build log thread.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.common.api.dependencies.auth import (
    CurrentUser,
    OptionalCurrentUser,
)
from app.common.api.dependencies.repositories import Repositories, RepositoriesDep
from app.common.api.utils.common_patterns import (
    PublicDeps,
    create_paginated_response,
    validate_pagination_params,
)
from app.common.api.utils.endpoint_decorators import crud_responses
from app.common.api.utils.image_utils import get_presigned_url_from_file_key
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.db.dynamo.build_lists import BuildList
from app.common.db.dynamo.build_logs import BuildLog, BuildLogPost
from app.common.db.dynamo.tombstones import live_or_none
from app.common.db.dynamo.users import User as DBUser
from app.domains.build_logs.schemas.build_log import (
    BuildLogPostCreate,
    BuildLogPostRead,
    BuildLogPostUpdate,
    BuildLogReadPaginated,
)

router = APIRouter()


def _require_build_list(repos: Repositories, build_list_id: UUID) -> BuildList:
    """Return the build list or raise 404."""
    build_list = repos.build_lists.get(build_list_id)
    if build_list is None:
        ResponsePatterns.raise_not_found("build list", build_list_id)
    assert build_list is not None
    return build_list


def _require_build_log(repos: Repositories, build_list_id: UUID, logger) -> BuildLog:
    """The build log for a build list; every build list is created with one."""
    build_log = repos.build_logs.for_build_list(build_list_id)
    if build_log is None:
        logger.error("Orphan build_list %s has no build_log; DATA-08 invariant violated", build_list_id)
        ResponsePatterns.raise_not_found("build log", build_list_id)
    assert build_log is not None
    return build_log


def _require_post(repos: Repositories, post_id: UUID) -> BuildLogPost:
    """Return the build log post or raise 404."""
    post = repos.build_log_posts.get(post_id)
    if post is None:
        ResponsePatterns.raise_not_found("build log post", post_id)
    assert post is not None
    return post


def _post_with_author(post: BuildLogPost, author: DBUser | None) -> BuildLogPostRead:
    """Read a post with its author's username and avatar attached."""
    author = live_or_none(author)
    post_data = BuildLogPostRead.model_validate(post)
    post_data.author_username = author.username if author else None
    post_data.author_image_url = (
        get_presigned_url_from_file_key((author.image_urls or [None])[0]) if author and author.image_urls else None
    )
    return post_data


def _authorize_post_change(repos: Repositories, post: BuildLogPost, current_user: DBUser, action: str, logger) -> None:
    """Refuse a change to a post unless the caller may make it.

    A post may be changed by its author, by the owner of the build list the thread belongs to, or
    by an admin.
    """
    build_log = repos.build_logs.get(post.build_log_id)
    if build_log is None:
        ResponsePatterns.raise_not_found("build log", post.build_log_id)
    assert build_log is not None

    build_list = repos.build_lists.get(build_log.build_list_id)
    if build_list is None:
        ResponsePatterns.raise_not_found("build list", build_log.build_list_id)
    assert build_list is not None

    allowed = (
        post.user_id == current_user.id
        or build_list.user_id == current_user.id
        or current_user.is_admin
        or current_user.is_superuser
    )
    if not allowed:
        logger.warning("Access denied: User %s attempted to %s build log post %s", current_user.id, action, post.id)
        ResponsePatterns.raise_forbidden(f"Not authorized to {action} this build log post")


@router.get(
    "/posts/count",
    responses={
        200: {"description": "Count of build log posts"},
    },
)
async def count_build_log_posts(
    deps: PublicDeps,
    repos: RepositoriesDep,
) -> dict[str, int]:
    """Get total count of build log posts.

    Public access - anyone can view the count.
    """
    logger = deps["logger"]
    count = repos.build_log_posts.count()
    logger.info("Retrieved build log posts count: %s", count)
    return {"count": count}


@router.get(
    "/build-list/{build_list_id}",
    responses=crud_responses("build log", "read", allow_public_read=True),
)
async def get_build_log_by_build_list(
    build_list_id: UUID,
    deps: PublicDeps,
    repos: RepositoriesDep,
    current_user: OptionalCurrentUser,
    skip: Annotated[int, Query(ge=0, description="Number of posts to skip")] = 0,
    limit: Annotated[int, Query(ge=1, le=100, description="Maximum number of posts to return")] = 10,
) -> BuildLogReadPaginated:
    """Get the build log thread for a specific build list.

    Public read access - anyone can view build logs.
    """
    logger = deps["logger"]

    _require_build_list(repos, build_list_id)
    build_log = _require_build_log(repos, build_list_id, logger)

    skip, limit = validate_pagination_params(skip=skip, limit=limit)

    all_posts = sorted(repos.build_log_posts.all_for_build_log(build_log.id), key=lambda p: (p.created_at, str(p.id)))
    total_posts = len(all_posts)
    posts = all_posts[skip : skip + limit]

    authors = repos.users.get_many([post.user_id for post in posts if post.user_id is not None])
    posts_with_authors: list[BuildLogPostRead] = [
        _post_with_author(post, authors.get(post.user_id) if post.user_id is not None else None) for post in posts
    ]

    paginated_response = create_paginated_response(
        data=posts_with_authors,
        total=total_posts,
        skip=skip,
        limit=limit,
        message="Build log retrieved successfully",
    )

    pagination_data = paginated_response["pagination"]
    pagination_mapped = {
        "current_page": pagination_data["current_page"],
        "total_pages": pagination_data["total_pages"],
        "total_items": pagination_data["total"],
        "items_per_page": pagination_data["limit"],
        "has_next": pagination_data["has_next"],
        "has_previous": pagination_data["has_previous"],
    }

    build_log_paginated = BuildLogReadPaginated(
        id=build_log.id,
        build_list_id=build_log.build_list_id,
        title=build_log.title,
        created_at=build_log.created_at,
        updated_at=build_log.updated_at,
        posts=paginated_response["data"],
        pagination=pagination_mapped,
    )

    user_info = f"User {current_user.id}" if current_user else "Anonymous user"
    logger.info(
        "%s: Retrieved build log %s for build list %s (skip: %s, limit: %s)",
        user_info,
        build_log.id,
        build_list_id,
        skip,
        limit,
    )

    return build_log_paginated


@router.post(
    "/build-list/{build_list_id}/posts",
    responses=crud_responses("build log post", "create"),
    status_code=status.HTTP_201_CREATED,
)
async def create_build_log_post(
    build_list_id: UUID,
    post_data: BuildLogPostCreate,
    deps: PublicDeps,
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> BuildLogPostRead:
    """Create a new post in a build log thread.

    Requires authentication.
    """
    logger = deps["logger"]

    _require_build_list(repos, build_list_id)
    build_log = _require_build_log(repos, build_list_id, logger)

    post = repos.build_log_posts.create(
        BuildLogPost(build_log_id=build_log.id, user_id=current_user.id, content=post_data.content)
    )

    logger.info("User %s created post %s in build log %s", current_user.id, post.id, build_log.id)

    return _post_with_author(post, current_user)


@router.put(
    "/posts/{post_id}",
    responses=crud_responses("build log post", "update"),
)
async def update_build_log_post(
    post_id: UUID,
    post_data: BuildLogPostUpdate,
    deps: PublicDeps,
    repos: RepositoriesDep,
    current_user: CurrentUser,
) -> BuildLogPostRead:
    """Update a build log post.

    Users can update their own posts, build list owners can update any post in their build log,
    or admins can update any post.
    """
    logger = deps["logger"]

    post = _require_post(repos, post_id)
    _authorize_post_change(repos, post, current_user, "update", logger)

    if post_data.content is not None:
        post = repos.build_log_posts.update(post.id, content=post_data.content)

    author = repos.users.get(post.user_id) if post.user_id is not None else None

    logger.info("User %s updated post %s", current_user.id, post.id)

    return _post_with_author(post, author)


@router.delete(
    "/posts/{post_id}",
    responses=crud_responses("build log post", "delete"),
)
async def delete_build_log_post(
    post_id: UUID,
    deps: PublicDeps,
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> dict[str, str]:
    """Delete a build log post.

    Users can delete their own posts, build list owners can delete any post in their build log,
    or admins can delete any post.
    """
    logger = deps["logger"]

    post = _require_post(repos, post_id)
    _authorize_post_change(repos, post, current_user, "delete", logger)

    repos.build_log_posts.delete(post.id)

    logger.info("User %s deleted post %s", current_user.id, post_id)

    return {"message": "Build log post deleted successfully"}
