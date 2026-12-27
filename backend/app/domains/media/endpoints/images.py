"""Image upload endpoint for S3.

Handles secure image uploads with validation and authentication.
Supports source URL tracking for deduplication (avoid re-downloading same images).
"""

import logging
from io import BytesIO
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from app.common.api.dependencies.auth import (
    CurrentAdminUser,
    CurrentUser,
)
from app.common.api.dependencies.repositories import Repositories, RepositoriesDep
from app.common.api.services.storage_service import storage_service
from app.common.db.dynamo.users import User as DBUser
from app.domains.media.utils.bucket_orphan_utils import get_all_referenced_file_keys
from app.domains.media.utils.image_url_utils import get_canonical_image_url, get_high_res_image_url
from app.domains.media.utils.remote_image_fetch import check_source_url, fetch_remote_image

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/by-source-url")
async def get_image_by_source_url(
    current_user: CurrentUser,
    repos: RepositoriesDep,
    source_url: Annotated[str, Query(description="Original URL the image was downloaded from")],
) -> dict[str, str]:
    """Check if we've already stored an image from this source URL (deduplication).

    Returns the existing file_key if found, so clients can skip re-uploading.
    """
    canonical = get_canonical_image_url(source_url)
    mapping = repos.image_source_mappings.get_by_source_url(canonical, current_user.id)
    if not mapping:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No cached image for this source URL")
    return {"file_key": mapping.file_key}


ALLOWED_ENTITY_TYPES = ["build_list", "part", "user", "car_generation", "build_log_post"]


def _authorize_image_target(
    entity_type: str,
    entity_id: UUID | None,
    current_user: DBUser,
    repos: Repositories,
) -> None:
    """Validate the entity type and the caller's right to attach an image to it.

    Shared by the byte upload and the server side fetch so the two routes cannot
    drift apart on who may write an image where.
    """
    if entity_type not in ALLOWED_ENTITY_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid entity_type. Allowed types: {', '.join(ALLOWED_ENTITY_TYPES)}",
        )

    if entity_type == "car_generation" and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can upload images for cars",
        )

    if not entity_id:
        return

    entity_owned = False
    if entity_type == "build_list":
        entity = repos.build_lists.get(entity_id)
        if entity and entity.user_id == current_user.id:
            entity_owned = True
    elif entity_type == "part":
        part = repos.parts.get(str(entity_id))
        if part and part.user_id == current_user.id:
            entity_owned = True
    elif entity_type == "user":
        if entity_id == current_user.id:
            entity_owned = True
    elif entity_type == "car_generation":
        entity_owned = True
    elif entity_type == "build_log_post":
        build_list = repos.build_lists.get(entity_id)
        if build_list:
            entity_owned = True
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Build list not found",
            )

    if not entity_owned:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Not authorized to upload images for this {entity_type}",
        )

    if entity_type == "part":
        from app.common.api.schemas.part import MAX_IMAGES_PER_PART

        part = repos.parts.get(str(entity_id))
        if part and len(part.image_urls or []) >= MAX_IMAGES_PER_PART:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Part already has the maximum number of images ({MAX_IMAGES_PER_PART}).",
            )


@router.post("/upload")
async def upload_image(
    entity_type: str,
    current_user: CurrentUser,
    repos: RepositoriesDep,
    file: Annotated[UploadFile, File()],
    entity_id: UUID | None = None,
    source_url: Annotated[
        str | None, Form(description="Original URL (for deduplication; skips upload if already stored)")
    ] = None,
) -> dict[str, str]:
    """Upload an image file to S3 bucket.

    The file is validated for security (type, size, content) and stored
    in S3 bucket. Returns the file key which should be stored
    """
    _authorize_image_target(entity_type, entity_id, current_user, repos)

    try:
        if source_url and source_url.strip():
            canonical = get_canonical_image_url(source_url)
            existing = repos.image_source_mappings.get_by_source_url(canonical, current_user.id)
            if existing:
                presigned_url = storage_service.get_presigned_url(existing.file_key)
                logger.info(
                    "User %s reused cached image for source URL (file_key=%s)", current_user.id, existing.file_key
                )
                return {
                    "file_key": existing.file_key,
                    "presigned_url": presigned_url,
                    "message": "Image already cached; reused existing",
                }

        force_square = entity_type == "user"
        file_key = storage_service.upload_image(
            file=file,
            entity_type=entity_type,
            user_id=current_user.id,
            entity_id=entity_id,
            force_square=force_square,
        )

        presigned_url = storage_service.get_presigned_url(file_key)

        logger.info("User %s uploaded image: %s", current_user.id, file_key)

        if source_url and source_url.strip() and entity_type == "part":
            try:
                canonical = get_canonical_image_url(source_url)
                repos.image_source_mappings.record(canonical, file_key, current_user.id)
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to store image source mapping: %s", e)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error during image upload")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during image upload",
        ) from e
    else:
        return {
            "file_key": file_key,
            "presigned_url": presigned_url,
            "message": "Image uploaded successfully",
        }


class FetchFromUrlRequest(BaseModel):
    """The source image URL the server should fetch, and what it is attached to."""

    source_url: str = Field(..., description="https URL of the image to fetch and store")
    entity_type: str = Field(..., description="Type of entity the image belongs to")
    entity_id: UUID | None = Field(None, description="Optional id of the entity being updated")


@router.post("/fetch-from-url")
async def fetch_image_from_url(
    body: FetchFromUrlRequest,
    current_user: CurrentUser,
    repos: RepositoriesDep,
) -> dict[str, str]:
    """Fetch an image from a public https URL server side and store it.

    The extension cannot read these bytes itself, so the server fetches them
    behind the same auth, authorization and validation as `/upload`.
    """
    _authorize_image_target(body.entity_type, body.entity_id, current_user, repos)

    source_url = body.source_url.strip()
    if not source_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="source_url is required")

    canonical = get_canonical_image_url(source_url)
    existing = repos.image_source_mappings.get_by_source_url(canonical, current_user.id)
    if existing:
        presigned_url = storage_service.get_presigned_url(existing.file_key)
        logger.info("User %s reused cached image for source URL (file_key=%s)", current_user.id, existing.file_key)
        return {
            "file_key": existing.file_key,
            "presigned_url": presigned_url,
            "message": "Image already cached; reused existing",
        }

    check_source_url(source_url)
    content, extension = fetch_remote_image(get_high_res_image_url(source_url))

    upload = UploadFile(filename=f"image.{extension}", file=BytesIO(content))

    try:
        file_key = storage_service.upload_image(
            file=upload,
            entity_type=body.entity_type,
            user_id=current_user.id,
            entity_id=body.entity_id,
            force_square=body.entity_type == "user",
        )
        presigned_url = storage_service.get_presigned_url(file_key)
        logger.info("User %s stored image fetched from source URL: %s", current_user.id, file_key)

        if body.entity_type == "part":
            try:
                repos.image_source_mappings.record(canonical, file_key, current_user.id)
            except Exception as e:  # noqa: BLE001
                logger.warning("Failed to store image source mapping: %s", e)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error storing fetched image")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while storing the image",
        ) from e
    else:
        return {
            "file_key": file_key,
            "presigned_url": presigned_url,
            "message": "Image fetched and stored successfully",
        }


@router.get("/presigned-url")
async def get_presigned_url(
    file_key: str,
    current_user: CurrentUser,
    expiration: int | None = None,
) -> dict[str, str]:
    """Generate a presigned URL for accessing an image in S3 bucket.

    The S3 bucket is private; presigned URLs are required to access images.
    These URLs are temporary and expire after the specified time (default: 24 hours).
    """
    storage_service.validate_file_key(file_key)

    if not storage_service.verify_file_key_ownership(file_key, current_user.id):
        logger.warning("User %s attempted to access file_key they don't own: %s", current_user.id, file_key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this image",
        )

    try:
        presigned_url = storage_service.get_presigned_url(file_key, expiration=expiration)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to generate presigned URL")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate image URL",
        ) from e
    else:
        return {
            "presigned_url": presigned_url,
            "file_key": file_key,
        }


@router.delete("/delete")
async def delete_image(
    file_key: str,
    current_user: CurrentUser,
) -> dict[str, str]:
    """Delete an image from S3 bucket.

    Only the owner of the image can delete it. Ownership is verified by checking
    the user_hash embedded in the file_key.
    """
    storage_service.validate_file_key(file_key)

    is_owner = storage_service.verify_file_key_ownership(file_key, current_user.id)
    if not is_owner and not current_user.is_admin:
        logger.warning("User %s attempted to delete file_key they don't own: %s", current_user.id, file_key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to delete this image",
        )

    try:
        success = storage_service.delete_image(file_key)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to delete image")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during image deletion",
        ) from e

    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete image",
        )
    actor = "Admin" if current_user.is_admin and not is_owner else "User"
    logger.info("%s %s deleted image: %s", actor, current_user.id, file_key)
    return {"message": "Image deleted successfully", "file_key": file_key}


@router.get("/admin/count")
async def get_bucket_object_count(
    current_user: CurrentAdminUser,
) -> dict[str, int]:
    """Get the total count of objects in the S3 bucket (admin only)."""
    try:
        count = storage_service.count_bucket_objects()
        logger.info("Admin %s retrieved bucket object count: %s", current_user.id, count)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get bucket object count")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while counting bucket objects",
        ) from e
    else:
        return {"count": count}


@router.get("/admin/count-by-entity-type")
async def get_bucket_object_count_by_entity_type(
    current_user: CurrentAdminUser,
) -> dict[str, Any]:
    """Admin-only: count bucket objects by entity type in one S3 list pass.

    Returns total keys, counts by standard upload prefix (entity_type segment), and keys that do not
    match the expected layout under ``other``.
    """
    try:
        summary = storage_service.count_bucket_objects_by_entity_prefix()
        logger.info("Admin %s retrieved bucket object counts by entity prefix", current_user.id)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get bucket object counts by entity type")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while summarizing bucket objects",
        ) from e
    else:
        return summary


@router.get("/admin/orphaned")
async def list_orphaned_bucket_objects(
    current_user: CurrentAdminUser,
) -> dict[str, int | list[str]]:
    """List bucket object keys that are not referenced by any entity (dry run).

    Admin only. Use this to preview what would be deleted by purge-orphaned.
    No objects are deleted.
    """
    try:
        referenced = get_all_referenced_file_keys()
        bucket_keys = storage_service.list_bucket_object_keys()
        orphaned = [k for k in bucket_keys if k not in referenced]
        logger.info(
            "Admin %s orphan dry run: %s orphaned of %s total (%s referenced)",
            current_user.id,
            len(orphaned),
            len(bucket_keys),
            len(referenced),
        )
        return {
            "orphaned_keys": orphaned,
            "count": len(orphaned),
            "total_bucket": len(bucket_keys),
            "total_referenced": len(referenced),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to list orphaned bucket objects")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while listing orphaned objects",
        ) from e


@router.post("/admin/purge-orphaned")
async def purge_orphaned_bucket_objects(
    current_user: CurrentAdminUser,
) -> dict[str, int | list[str]]:
    """Delete bucket objects that are not referenced by any entity (orphans).

    Admin only. Non-destructive: only objects with no DB reference are removed.
    Referenced keys come from: part (image_urls), user (image_urls),
    """
    try:
        referenced = get_all_referenced_file_keys()
        bucket_keys = storage_service.list_bucket_object_keys()
        orphaned = [k for k in bucket_keys if k not in referenced]

        deleted_keys: list[str] = []
        for key in orphaned:
            if storage_service.delete_image(key):
                deleted_keys.append(key)

        logger.info("Admin %s purged %s orphaned bucket objects", current_user.id, len(deleted_keys))
        return {
            "deleted": len(deleted_keys),
            "deleted_keys": deleted_keys,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to purge orphaned bucket objects")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while purging orphaned objects",
        ) from e
