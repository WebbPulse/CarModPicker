"""Request and response schemas for user submitted bug reports."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class BugReportStatus(str, Enum):  # noqa: UP042
    """Lifecycle state of a bug report."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class BugReportPriority(str, Enum):  # noqa: UP042
    """Triage priority of a bug report."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class BugReportCreate(BaseModel):
    """Request body for filing a bug report."""

    title: str
    description: str
    steps_to_reproduce: str | None = None
    expected_behavior: str | None = None
    actual_behavior: str | None = None
    browser_info: str | None = None
    device_info: str | None = None
    screenshot_url: str | None = None


class BugReportUpdate(BaseModel):
    """Request body for an admin triaging a bug report."""

    status: BugReportStatus | None = None
    priority: BugReportPriority | None = None
    admin_notes: str | None = None
    assigned_to: UUID | None = None


class BugReportRead(BaseModel):
    """A bug report as returned to clients."""

    id: UUID
    user_id: UUID | None = None
    title: str
    description: str
    steps_to_reproduce: str | None = None
    expected_behavior: str | None = None
    actual_behavior: str | None = None
    browser_info: str | None = None
    device_info: str | None = None
    screenshot_url: str | None = None
    status: str
    priority: str
    admin_notes: str | None = None
    assigned_to: UUID | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BugReportWithDetails(BugReportRead):
    """A bug report with reporter and assignee usernames resolved."""

    reporter_username: str | None = None
    assignee_username: str | None = None

    model_config = ConfigDict(from_attributes=True)
