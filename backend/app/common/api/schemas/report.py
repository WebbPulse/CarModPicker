"""Request and response schemas for user submitted content reports."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ReportReason(str, Enum):  # noqa: UP042
    """Why a user reported an entity."""

    INAPPROPRIATE_CONTENT = "inappropriate_content"
    SPAM = "spam"
    INACCURATE = "inaccurate"
    DUPLICATE = "duplicate"
    OTHER = "other"


class ReportStatus(str, Enum):  # noqa: UP042
    """Moderation state of a report."""

    PENDING = "pending"
    REVIEWED = "reviewed"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class ReportEntityType(str, Enum):  # noqa: UP042
    """Kind of entity a report targets."""

    BUILD_LIST = "build_list"
    PART = "part"


EntityType = ReportEntityType


class ReportCreate(BaseModel):
    """Request body for filing a report."""

    reason: ReportReason
    description: str | None = None


class ReportUpdate(BaseModel):
    """Request body for a moderator acting on a report."""

    status: ReportStatus
    admin_notes: str | None = None


class ReportRead(BaseModel):
    """A report as returned to clients."""

    id: UUID
    user_id: UUID
    entity_type: str
    entity_id: UUID
    reason: str
    description: str | None = None
    status: str
    admin_notes: str | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportWithDetails(ReportRead):
    """A report with reporter, reviewer and target names resolved."""

    reporter_username: str
    entity_name: str
    entity_description: str | None = None
    reviewer_username: str | None = None

    model_config = ConfigDict(from_attributes=True)
