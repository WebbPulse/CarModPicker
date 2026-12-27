"""Image dedup cache mapping a canonical source URL to its stored S3 key.

Keeps the same product image from being uploaded twice across one user's
parts or scrape sessions. Mappings are scoped to the user who stored the
image, so one user cannot point a source URL at their own upload for
everyone else. ``source_url-index`` answers the lookup.
"""

from datetime import datetime
from uuid import UUID

from pydantic import Field
from uuid6 import uuid7

from app.common.db.dynamo.models import DynamoModel, utc_now
from app.common.db.dynamo.repository import DynamoRepository
from app.common.db.dynamo.tables import IMAGE_SOURCE_MAPPINGS

SOURCE_URL_INDEX = "source_url-index"


class ImageSourceMapping(DynamoModel):
    """One stored image keyed by the canonical URL it came from."""

    id: UUID = Field(default_factory=uuid7)  # pyright: ignore[reportIncompatibleVariableOverride]
    source_url: str
    file_key: str
    user_id: UUID | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ImageSourceMappingRepository(DynamoRepository[ImageSourceMapping]):
    """The source URL to stored file key mapping."""

    def __init__(self, *, read_only: bool = False) -> None:
        """Bind to the image source mappings table.

        Args:
            read_only: Refuse every write with `ReadOnlyTable`.
        """
        super().__init__(ImageSourceMapping, IMAGE_SOURCE_MAPPINGS, read_only=read_only)

    def get_by_source_url(self, source_url: str, user_id: UUID) -> ImageSourceMapping | None:
        """This user's mapping for the source URL, or None when they have not stored it yet."""
        for mapping in self.query_all(SOURCE_URL_INDEX, source_url, reason="lookup-without-index"):
            if mapping.user_id == user_id:
                return mapping
        return None

    def record(self, source_url: str, file_key: str, user_id: UUID) -> ImageSourceMapping:
        """Remember ``file_key`` for ``source_url`` on behalf of ``user_id``; their existing mapping wins."""
        existing = self.get_by_source_url(source_url, user_id)
        if existing is not None:
            return existing
        return self.create(ImageSourceMapping(source_url=source_url, file_key=file_key, user_id=user_id))

    def all_file_keys(self) -> set[str]:
        """Every stored file key, for reconciling against the bucket."""
        return {mapping.file_key for mapping in self.scan_all(reason="cleanup-sweep")}

    def count(self) -> int:
        """How many mappings exist."""
        return len(self.scan_all(reason="client-side-aggregate"))
