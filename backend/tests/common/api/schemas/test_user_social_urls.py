"""Tests that profile social links are accepted only on each platform's real host."""

import pytest
from pydantic import ValidationError

from app.common.api.schemas.user import UserUpdate


@pytest.mark.parametrize(
    ("field", "url"),
    [
        ("instagram_url", "https://instagram.com/someone"),
        ("instagram_url", "https://www.instagram.com/someone"),
        ("instagram_url", "https://WWW.Instagram.COM/someone"),
        ("instagram_url", "http://instagram.com/someone"),
        ("facebook_url", "https://fb.me/someone"),
        ("facebook_url", "https://m.facebook.com/someone"),
        ("reddit_url", "https://old.reddit.com/u/someone"),
        ("youtube_url", "https://youtu.be/abc"),
        ("tiktok_url", "https://www.tiktok.com/@someone"),
    ],
)
def test_accepts_platform_host_and_subdomains(field: str, url: str) -> None:
    """A link on the platform's host or one of its subdomains is kept."""
    update = UserUpdate.model_validate({field: url})

    assert getattr(update, field) is not None


@pytest.mark.parametrize(
    ("field", "url"),
    [
        ("instagram_url", "https://instagram.com.evil.example/login"),
        ("instagram_url", "https://evilinstagram.com/someone"),
        ("instagram_url", "https://instagram.com@evil.example/someone"),
        ("instagram_url", "https://evil.example/instagram.com"),
        ("facebook_url", "https://notfb.me/"),
        ("facebook_url", "https://facebook.com.evil.example/"),
        ("youtube_url", "https://notyoutu.be/abc"),
        ("reddit_url", "https://reddit.com.evil.example/u/someone"),
        ("tiktok_url", "https://tiktok.community/@someone"),
    ],
)
def test_rejects_lookalike_hosts(field: str, url: str) -> None:
    """A host that only contains the platform's name is refused."""
    with pytest.raises(ValidationError, match="profile link"):
        UserUpdate.model_validate({field: url})


def test_rejects_non_http_scheme() -> None:
    """A non-web scheme on the platform host is refused."""
    with pytest.raises(ValidationError, match="HTTP or HTTPS"):
        UserUpdate.model_validate({"instagram_url": "javascript://instagram.com/%0aalert(1)"})
