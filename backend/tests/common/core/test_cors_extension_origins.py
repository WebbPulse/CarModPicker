"""CORS admits the CarModPicker extension by id, and nothing else.

No wildcard extension origin and no literal null origin, both with credentials on.
"""

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from app.common.core.config import Settings, settings

STORE_EXTENSION_ID = "dbglgmnnfandmnacdpibkfggkadjikkg"
STORE_ORIGIN = f"chrome-extension://{STORE_EXTENSION_ID}"


def _settings(**overrides: object) -> Settings:
    """Build a Settings instance from overrides with no env file."""
    return Settings(_env_file=None, SECRET_KEY="x", **overrides)  # type: ignore[call-arg]


def test_store_extension_origin_is_allowed_by_default() -> None:
    """No Terraform or Lambda env change is needed for the shipped extension."""
    s = _settings()
    assert STORE_ORIGIN in s.cors_allow_origins
    assert s.chrome_extension_origins_list == [STORE_ORIGIN]


def test_null_origin_is_not_allowed() -> None:
    """The literal null origin is never allowed, in any environment."""
    for environment in ("development", "staging", "production"):
        s = _settings(APP_ENVIRONMENT=environment)
        assert "null" not in s.cors_allow_origins


def test_unknown_extension_id_is_not_allowed() -> None:
    """An extension id that is not configured is not an allowed origin."""
    s = _settings()
    assert "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" not in s.cors_allow_origins


def test_additional_ids_can_be_added_for_an_unpacked_build() -> None:
    """Staging may carry a developer's unpacked id alongside the store id."""
    unpacked = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    s = _settings(CHROME_EXTENSION_IDS=f"{STORE_EXTENSION_ID},{unpacked}")
    assert s.chrome_extension_origins_list == [STORE_ORIGIN, f"chrome-extension://{unpacked}"]


def test_ids_may_be_given_with_or_without_the_scheme_and_are_deduplicated() -> None:
    """Configured ids accept an optional scheme and collapse duplicates."""
    s = _settings(CHROME_EXTENSION_IDS=f"{STORE_EXTENSION_ID}, {STORE_ORIGIN} ,{STORE_EXTENSION_ID}")
    assert s.chrome_extension_origins_list == [STORE_ORIGIN]


def test_empty_extension_ids_yields_no_extension_origins() -> None:
    """An empty id list yields no extension origins at all."""
    s = _settings(CHROME_EXTENSION_IDS="")
    assert s.chrome_extension_origins_list == []
    assert not any(o.startswith("chrome-extension://") for o in s.cors_allow_origins)


def _preflight(client: TestClient, origin: str) -> Response:
    """Send a credentialed CORS preflight for GET /health from the given origin."""
    return client.options(
        "/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )


def test_preflight_from_the_store_extension_succeeds_with_credentials(client: TestClient) -> None:
    """The store extension origin passes preflight with credentials allowed."""
    response = _preflight(client, STORE_ORIGIN)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == STORE_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


def test_preflight_from_an_unknown_extension_is_refused(client: TestClient) -> None:
    """The wildcard regex used to let this through."""
    response = _preflight(client, "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    assert "access-control-allow-origin" not in response.headers


def test_preflight_from_the_null_origin_is_refused(client: TestClient) -> None:
    """The null origin is refused at preflight."""
    response = _preflight(client, "null")
    assert "access-control-allow-origin" not in response.headers


def test_preflight_from_an_unrelated_site_is_refused(client: TestClient) -> None:
    """An unrelated site is refused at preflight."""
    response = _preflight(client, "https://evil.example.com")
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("origin", ["http://localhost:4000", "http://localhost:3000"])
def test_preflight_from_the_configured_frontend_origins_succeeds(client: TestClient, origin: str) -> None:
    """Configured frontend origins pass preflight with credentials allowed."""
    if origin not in settings.cors_allow_origins:
        pytest.skip(f"{origin} is not in this environment's ALLOWED_ORIGINS")
    response = _preflight(client, origin)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"


API_CLIENT_HEADERS = ["x-request-id", "x-retry-attempt"]


@pytest.mark.parametrize("header", API_CLIENT_HEADERS)
def test_api_client_headers_are_allowed_on_preflight(client: TestClient, header: str) -> None:
    """`@webbpulse/api-client` sends `x-request-id` always, `x-retry-attempt` on retries.

    Omitting either from `allow_headers` failed the preflight with 400
    "Disallowed CORS headers", which broke every browser call.
    """
    response = client.options(
        "/health",
        headers={
            "Origin": STORE_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": header,
        },
    )
    assert response.status_code == 200
    allowed = {h.strip().lower() for h in response.headers["access-control-allow-headers"].split(",")}
    assert header in allowed


def test_full_api_client_header_set_passes_preflight(client: TestClient) -> None:
    """The real browser preflight sends these together with content-type."""
    response = client.options(
        "/health",
        headers={
            "Origin": STORE_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "content-type,authorization," + ",".join(API_CLIENT_HEADERS),
        },
    )
    assert response.status_code == 200
    allowed = {h.strip().lower() for h in response.headers["access-control-allow-headers"].split(",")}
    assert {"content-type", "authorization", *API_CLIENT_HEADERS} <= allowed


def test_allowed_origins_csv_feeds_the_base_cors_origins() -> None:
    """`ALLOWED_ORIGINS` as CSV becomes the base's `cors_allow_origins`, extension last."""
    s = _settings(ALLOWED_ORIGINS=" https://a.example , ,https://b.example")
    assert s.cors_allow_origins == ["https://a.example", "https://b.example", STORE_ORIGIN]


def test_allowed_origins_json_list_is_accepted() -> None:
    """`ALLOWED_ORIGINS` may also be a JSON list of strings, as the base parses it."""
    s = _settings(ALLOWED_ORIGINS='["https://a.example", "https://b.example"]')
    assert s.cors_allow_origins == ["https://a.example", "https://b.example", STORE_ORIGIN]


def test_allowed_origins_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The deployed functions set `ALLOWED_ORIGINS` in the environment, and it is honoured."""
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://staging.carmodpicker.com,https://api.staging.carmodpicker.com")
    s = Settings(_env_file=None, SECRET_KEY="x")  # type: ignore[call-arg]
    assert s.cors_allow_origins == [
        "https://staging.carmodpicker.com",
        "https://api.staging.carmodpicker.com",
        STORE_ORIGIN,
    ]


def test_a_configured_extension_origin_is_not_duplicated() -> None:
    """An extension origin already listed in `ALLOWED_ORIGINS` appears once."""
    s = _settings(ALLOWED_ORIGINS=f"https://a.example,{STORE_ORIGIN}")
    assert s.cors_allow_origins == ["https://a.example", STORE_ORIGIN]


def test_a_configured_null_origin_is_dropped() -> None:
    """A literal `null` written into `ALLOWED_ORIGINS` never reaches CORS."""
    s = _settings(ALLOWED_ORIGINS="null,https://a.example")
    assert s.cors_allow_origins == ["https://a.example", STORE_ORIGIN]


def test_the_default_origins_cover_every_carmodpicker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """With nothing set, the defaults admit local, staging and production hosts.

    Args:
        monkeypatch: Clears any `ALLOWED_ORIGINS` the runner sets.
    """
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    origins = _settings().cors_allow_origins
    for origin in (
        "http://localhost:4000",
        "https://carmodpicker.com",
        "https://www.carmodpicker.com",
        "https://staging.carmodpicker.com",
    ):
        assert origin in origins
