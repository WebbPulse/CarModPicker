"""Tests that profile social links are accepted and served only on each platform's real host."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.common.api.schemas.user import PublicUserRead, UserRead, UserUpdate
from app.common.db.dynamo.users import User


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


@pytest.mark.parametrize("schema", [PublicUserRead, UserRead])
@pytest.mark.parametrize(
    ("field", "url"),
    [
        ("instagram_url", "https://instagram.com.evil.example/x"),
        ("facebook_url", "https://notfb.me/x"),
        ("reddit_url", "https://reddit.com.evil.example/u/x"),
        ("youtube_url", "https://notyoutu.be/x"),
        ("tiktok_url", "https://tiktok.community/@x"),
        ("instagram_url", "javascript://instagram.com/%0aalert(1)"),
        ("instagram_url", "not a url"),
        ("instagram_url", f"https://instagram.com/{'x' * 500}"),
    ],
)
def test_read_drops_stored_link_that_fails_validation(
    schema: type[PublicUserRead | UserRead], field: str, url: str
) -> None:
    """A stored link the current check refuses is read as null without failing the read."""
    user = User.model_validate({"id": uuid4(), "username": "someone", "email": "someone@example.com", field: url})

    read = schema.model_validate(user)

    assert read.username == "someone"
    assert read.model_dump()[field] is None


@pytest.mark.parametrize("schema", [PublicUserRead, UserRead])
def test_read_keeps_valid_stored_links(schema: type[PublicUserRead | UserRead]) -> None:
    """Every platform's valid stored link is served unchanged, beside one that is dropped."""
    links = {
        "facebook_url": "https://www.facebook.com/someone",
        "reddit_url": "https://old.reddit.com/u/someone",
        "youtube_url": "https://youtu.be/abc",
        "tiktok_url": "https://www.tiktok.com/@someone",
    }
    user = User.model_validate(
        {
            "username": "someone",
            "email": "someone@example.com",
            "instagram_url": "https://instagram.com.evil.example/x",
            **links,
        }
    )

    served = schema.model_validate(user).model_dump()

    assert {field: served[field] for field in links} == links
    assert served["instagram_url"] is None
