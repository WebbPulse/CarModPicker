"""Request and response schemas for part listings at retailers."""

from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.api.schemas.retailer import RetailerRead


def listing_url_error(url: str, retailer_domain: str | None = None) -> str | None:
    """Explain why a URL cannot be a listing's product URL.

    A listing URL is rendered as the "View at retailer" link under the
    retailer's name, so it must be https, name a host without credentials, and,
    when the retailer has a domain, sit on that domain or a subdomain of it.

    Args:
        url: The candidate product URL.
        retailer_domain: The retailer's domain, or None when it has none.

    Returns:
        A message naming the problem, or None when the URL is acceptable.
    """
    try:
        parsed = urlsplit(url.strip())
        host = parsed.hostname
        has_credentials = parsed.username is not None or parsed.password is not None
    except ValueError:
        return "Product URL is not a valid URL."
    if parsed.scheme.lower() != "https":
        return "Product URL must use https."
    if not host or has_credentials:
        return "Product URL must name a host and carry no credentials."
    if retailer_domain and retailer_domain.strip():
        base = retailer_domain.strip().lower().removeprefix("www.")
        if host != base and not host.endswith(f".{base}"):
            return f"Product URL must be on the retailer's domain, {base}."
    return None


def _validated_listing_url(value: str | None) -> str | None:
    """Pass a blank or acceptable listing URL through, and reject any other.

    Args:
        value: The submitted product URL.

    Returns:
        The value unchanged.

    Raises:
        ValueError: When the URL is not an https URL with a host.
    """
    if value is None or not value.strip():
        return value
    problem = listing_url_error(value)
    if problem is not None:
        raise ValueError(problem)
    return value


class PartListingBase(BaseModel):
    """Fields shared by every part listing schema."""

    part_id: UUID = Field(..., description="Part ID")
    retailer_id: UUID = Field(..., description="Retailer ID")
    product_url: str | None = Field(None, description="Product page URL at this retailer")
    last_known_price_cents: int | None = Field(None, ge=0, description="Last known price in cents")
    last_price_updated_at: datetime | None = Field(None, description="When last price was observed")


class PartListingCreate(BaseModel):
    """Request body for creating a part listing."""

    part_id: UUID = Field(..., description="Part ID")
    retailer_id: UUID = Field(..., description="Retailer ID")
    product_url: str | None = Field(None, description="Product page URL at this retailer")
    price_cents: int | None = Field(None, ge=0, description="Initial price in cents (creates first price history)")

    @field_validator("product_url")
    @classmethod
    def _check_product_url(cls, value: str | None) -> str | None:
        """Reject a product URL that is not https with a host."""
        return _validated_listing_url(value)


class PartListingUpdate(BaseModel):
    """Request body for updating a part listing."""

    product_url: str | None = Field(None, description="Product page URL at this retailer")
    last_known_price_cents: int | None = Field(None, ge=0, description="Last known price in cents")
    last_price_updated_at: datetime | None = Field(None, description="When last price was observed")

    @field_validator("product_url")
    @classmethod
    def _check_product_url(cls, value: str | None) -> str | None:
        """Reject a product URL that is not https with a host."""
        return _validated_listing_url(value)


class PartListingRead(PartListingBase):
    """A part listing as returned to clients."""

    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PartListingReadWithRetailer(PartListingRead):
    """A part listing with its retailer resolved."""

    retailer: RetailerRead

    model_config = ConfigDict(from_attributes=True)
