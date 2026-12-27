"""Request and response schemas for user accounts and profiles."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    field_serializer,
    field_validator,
    model_validator,
)

from app.common.api.schemas.auth import OAuthAccountRead
from app.common.api.schemas.part import apply_image_url_presigning

SOCIAL_URL_MAX_LENGTH = 500

SOCIAL_PLATFORM_HOSTS = {
    "instagram": ["instagram.com"],
    "facebook": ["facebook.com", "fb.com", "fb.me"],
    "reddit": ["reddit.com"],
    "youtube": ["youtube.com", "youtu.be"],
    "tiktok": ["tiktok.com"],
}


def _is_allowed_host(host: str, allowed_hosts: list[str]) -> bool:
    """Report whether a hostname is one of the allowed hosts or a subdomain of one.

    Args:
        host: The URL's hostname, in any case, optionally with a trailing dot.
        allowed_hosts: The platform's registrable hosts, lowercase.

    Returns:
        True when the host equals an allowed host or ends with "." plus one.
    """
    normalized = host.lower().rstrip(".")
    return any(normalized == allowed or normalized.endswith(f".{allowed}") for allowed in allowed_hosts)


def _validate_social_url(value: Any, platform: str, allowed_hosts: list[str]) -> str | None:
    """Validate optional URL: allow None/empty; otherwise require HTTP(S) on the platform's host or a subdomain."""
    if value is None or not (isinstance(value, str) and value.strip()):
        return None
    value = value.strip()
    try:
        url = AnyHttpUrl(value)
    except Exception as exc:
        msg = "Must be a valid HTTP or HTTPS URL"
        raise ValueError(msg) from exc
    if len(value) > SOCIAL_URL_MAX_LENGTH:
        msg = f"URL must be at most {SOCIAL_URL_MAX_LENGTH} characters"
        raise ValueError(msg)
    if not _is_allowed_host(url.host or "", allowed_hosts):
        msg = f"URL must be a {platform} profile link (e.g. https://{allowed_hosts[0]}/...)"
        raise ValueError(msg)
    return str(url)


def _drop_invalid_social_url(platform: str) -> BeforeValidator:
    """Build a validator that reads a stored link as null when it would be refused on write.

    Args:
        platform: The platform's key in `SOCIAL_PLATFORM_HOSTS`.

    Returns:
        A validator that never raises, so one bad link cannot fail a whole response.
    """
    allowed_hosts = SOCIAL_PLATFORM_HOSTS[platform]

    def drop_invalid(value: object) -> str | None:
        """Return the normalised link, or None when it fails the write-time check."""
        try:
            return _validate_social_url(value, platform, allowed_hosts)
        except ValueError:
            return None

    return BeforeValidator(drop_invalid)


StoredInstagramUrl = Annotated[str | None, _drop_invalid_social_url("instagram")]
StoredFacebookUrl = Annotated[str | None, _drop_invalid_social_url("facebook")]
StoredRedditUrl = Annotated[str | None, _drop_invalid_social_url("reddit")]
StoredYoutubeUrl = Annotated[str | None, _drop_invalid_social_url("youtube")]
StoredTiktokUrl = Annotated[str | None, _drop_invalid_social_url("tiktok")]


class UserUpdate(BaseModel):
    """Request body for a user editing their own account.

    Carries no `email`: the address moves only through the identity email change flow,
    which mails a link to the new address before swapping it in.
    """

    username: str | None = None
    disabled: bool | None = None
    image_urls: list[str] | None = None
    instagram_url: str | None = None
    facebook_url: str | None = None
    reddit_url: str | None = None
    youtube_url: str | None = None
    tiktok_url: str | None = None
    session_expire_minutes: int | None = None

    @model_validator(mode="before")
    @classmethod
    def refuse_email(cls, data: Any) -> Any:
        """Refuse an `email` key rather than drop it, so a caller learns where the change belongs."""
        if isinstance(data, dict) and "email" in data:
            msg = "Change your email address through POST /api/auth/email/change."
            raise ValueError(msg)
        return data

    @field_validator("instagram_url", mode="before")
    @classmethod
    def validate_instagram_url(cls, v: str | None) -> str | None:
        """Normalise and require an Instagram profile URL."""
        return _validate_social_url(v, "Instagram", SOCIAL_PLATFORM_HOSTS["instagram"])

    @field_validator("facebook_url", mode="before")
    @classmethod
    def validate_facebook_url(cls, v: str | None) -> str | None:
        """Normalise and require a Facebook profile URL."""
        return _validate_social_url(v, "Facebook", SOCIAL_PLATFORM_HOSTS["facebook"])

    @field_validator("reddit_url", mode="before")
    @classmethod
    def validate_reddit_url(cls, v: str | None) -> str | None:
        """Normalise and require a Reddit profile URL."""
        return _validate_social_url(v, "Reddit", SOCIAL_PLATFORM_HOSTS["reddit"])

    @field_validator("youtube_url", mode="before")
    @classmethod
    def validate_youtube_url(cls, v: str | None) -> str | None:
        """Normalise and require a YouTube profile URL."""
        return _validate_social_url(v, "YouTube", SOCIAL_PLATFORM_HOSTS["youtube"])

    @field_validator("tiktok_url", mode="before")
    @classmethod
    def validate_tiktok_url(cls, v: str | None) -> str | None:
        """Normalise and require a TikTok profile URL."""
        return _validate_social_url(v, "TikTok", SOCIAL_PLATFORM_HOSTS["tiktok"])


class AdminUserUpdate(BaseModel):
    """Request body for an admin editing any account."""

    username: str | None = None
    email: EmailStr | None = None
    disabled: bool | None = None
    image_urls: list[str] | None = None
    is_admin: bool | None = None
    email_verified: bool | None = None
    subscription_tier: str | None = None
    subscription_status: str | None = None
    subscription_expires_at: datetime | None = None

    @field_validator("subscription_tier", mode="before")
    @classmethod
    def validate_subscription_tier(cls, v: Any) -> str | None:
        """Accept only a known subscription tier."""
        if v is None:
            return None
        s = str(v).strip().lower() if isinstance(v, str) else v
        if s not in ("free", "premium"):
            msg = "subscription_tier must be 'free' or 'premium'"
            raise ValueError(msg)
        return s

    @field_validator("subscription_status", mode="before")
    @classmethod
    def validate_subscription_status(cls, v: Any) -> str | None:
        """Accept only a known subscription status."""
        if v is None:
            return None
        s = str(v).strip().lower() if isinstance(v, str) else v
        if s not in ("active", "cancelled", "expired"):
            msg = "subscription_status must be 'active', 'cancelled', or 'expired'"
            raise ValueError(msg)
        return s


class PublicUserRead(BaseModel):
    """A user profile as shown to other users."""

    id: UUID
    username: str
    disabled: bool
    image_urls: list[str] | None = None
    is_superuser: bool
    is_admin: bool
    is_service_account: bool = False
    subscription_tier: str
    subscription_status: str
    subscription_expires_at: datetime | None = None
    instagram_url: StoredInstagramUrl = None
    facebook_url: StoredFacebookUrl = None
    reddit_url: StoredRedditUrl = None
    youtube_url: StoredYoutubeUrl = None
    tiktok_url: StoredTiktokUrl = None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("image_urls")
    def serialize_image_urls(self, value: list[str] | None) -> list[str] | None:
        """Convert file keys to presigned URLs when serializing response."""
        return apply_image_url_presigning(value)


class UserRead(BaseModel):
    """A user account as returned to its owner."""

    id: UUID
    username: str
    email: str
    disabled: bool
    email_verified: bool
    image_urls: list[str] | None = None
    is_superuser: bool
    is_admin: bool
    is_service_account: bool = False
    subscription_tier: str
    subscription_status: str
    subscription_expires_at: datetime | None = None
    totp_enabled: bool = False
    instagram_url: StoredInstagramUrl = None
    facebook_url: StoredFacebookUrl = None
    reddit_url: StoredRedditUrl = None
    youtube_url: StoredYoutubeUrl = None
    tiktok_url: StoredTiktokUrl = None
    session_expire_minutes: int | None = None
    oauth_accounts: list[OAuthAccountRead] = []

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("image_urls")
    def serialize_image_urls(self, value: list[str] | None) -> list[str] | None:
        """Convert file keys to presigned URLs when serializing response."""
        return apply_image_url_presigning(value)
