"""Tests for canonical image URL normalisation (CAR-168)."""

import pytest

from app.domains.media.utils.image_url_utils import get_canonical_image_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://wired.com/a.jpg", "https://wired.com/a.jpg"),
        ("https://web.example.com/a.jpg", "https://web.example.com/a.jpg"),
        ("https://w.example.com/a.jpg", "https://w.example.com/a.jpg"),
        ("https://www.wired.com/a.jpg", "https://wired.com/a.jpg"),
        ("https://WWW.Wired.com/a.jpg", "https://wired.com/a.jpg"),
        ("https://wwww.example.com/a.jpg", "https://wwww.example.com/a.jpg"),
    ],
)
def test_canonical_url_removes_only_literal_www_prefix(url: str, expected: str) -> None:
    """Only a literal ``www.`` host prefix is removed; other leading ``w`` and ``.`` survive.

    Args:
        url: The image URL to normalise.
        expected: The canonical URL it must map to.
    """
    assert get_canonical_image_url(url) == expected


def test_distinct_hosts_do_not_collide() -> None:
    """Hosts that differ only by leading ``w`` characters keep distinct canonical URLs."""
    assert get_canonical_image_url("https://w.example.com/a.jpg") != get_canonical_image_url(
        "https://example.com/a.jpg"
    )


def test_canonical_url_strips_size_params_and_keeps_others() -> None:
    """Size params are dropped and the remaining query is kept."""
    url = "https://www.cdn.example.com/p.jpg?width=416&v=3&h=10"
    assert get_canonical_image_url(url) == "https://cdn.example.com/p.jpg?v=3"
