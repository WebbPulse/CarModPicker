"""Request and response schemas for parts within a build list."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.api.schemas.part import PartRead

INT32_MAX: int = 2_147_483_647


class BuildListPartCreate(BaseModel):
    """Request body for adding a part to a build list."""

    part_id: UUID | None = None
    quantity: int = Field(1, ge=1, description="Quantity of the part")
    notes: str | None = None
    build_list_phase_id: UUID | None = None


class BuildListPartUpdate(BaseModel):
    """Request body for updating a build list part."""

    quantity: int | None = Field(None, ge=1, description="Quantity of the part")
    notes: str | None = None
    purchased: bool | None = None
    build_list_phase_id: UUID | None = None


class BuildListPartRead(BaseModel):
    """A build list part as returned to clients."""

    id: UUID
    build_list_id: UUID
    part_id: UUID
    added_by: UUID
    quantity: int
    notes: str | None = None
    purchased: bool
    added_at: datetime
    build_list_phase_id: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class BuildListPartReadWithPart(BaseModel):
    """A build list part with its part and phase name resolved."""

    id: UUID
    build_list_id: UUID
    part_id: UUID
    added_by: UUID
    quantity: int
    notes: str | None = None
    purchased: bool
    added_at: datetime
    build_list_phase_id: UUID | None = None
    phase_name: str | None = None
    part: PartRead

    model_config = ConfigDict(from_attributes=True)


class CreatePartAndAddToBuildListRequest(BaseModel):
    """Request model for creating a part and adding it to a build list."""

    name: str
    description: str | None = None
    image_urls: list[str] | None = None
    product_url: str | None = None
    category_id: UUID
    car_ids: list[UUID] | None = None
    is_universal: bool = False
    part_manufacturer_id: UUID
    part_number: str | None = None
    gtin: str | None = Field(None, description="UPC/EAN/GTIN for dedup (digits only stored)")
    retailer_id: UUID | None = None
    price_cents: int | None = Field(None, ge=0, le=2147483647, description="Price in cents for this retailer")

    quantity: int = Field(1, ge=1, description="Quantity of the part")
    notes: str | None = None
    build_list_phase_id: UUID | None = None

    @field_validator("price_cents")
    @classmethod
    def validate_price_cents(cls, v: int | None) -> int | None:
        """Reject prices outside the stored integer range."""
        if v is not None and (v < 0 or v > INT32_MAX):
            msg = "Price must be between 0 and 2,147,483,647 (max PostgreSQL integer)"
            raise ValueError(msg)
        return v
