"""Request and response schemas for part price alerts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class PartPriceAlertCreate(BaseModel):
    """Body for POST /api/part-price-alerts/."""

    part_id: UUID = Field(..., description="ID of the part to subscribe to")
    threshold_cents: int = Field(..., ge=0, description="Notify when observed price <= this threshold (cents)")


class PartPriceAlertUpdate(BaseModel):
    """Body for PATCH /api/part-price-alerts/{id}."""

    threshold_cents: int | None = Field(default=None, ge=0, description="New threshold in cents")
    active: bool | None = Field(default=None, description="Whether the alert is active")


class PartPriceAlertRead(BaseModel):
    """Response shape for a single alert."""

    id: UUID
    user_id: UUID
    part_id: UUID
    threshold_cents: int = Field(..., ge=0)
    active: bool
    last_fired_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PartPriceAlertUnsubscribe(BaseModel):
    """Body for the unsubscribe preview and confirm endpoints."""

    token: SecretStr = Field(..., description="The signed token from the emailed unsubscribe link")


class PartPriceAlertUnsubscribePreview(BaseModel):
    """Which alert an unsubscribe link turns off."""

    part_name: str | None = Field(..., description="The watched part's name, null when the part is gone")
