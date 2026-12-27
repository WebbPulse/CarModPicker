"""SSRF-hardened fetch of a caller-supplied remote image into memory.

The network guard is `webbpulse.http.safe_client`: https only, every resolved
address public, each connection pinned to the checked address, every redirect
hop re-resolved and re-checked, and one size cap and deadline per request.
This module keeps only what is image specific and maps the client's refusals
onto client-safe `RemoteImageError` responses.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Final

from fastapi import HTTPException, status

from app.common.core.config import settings

if TYPE_CHECKING:  # pragma: no cover
    import httpx
    from webbpulse.http.safe_client import Clock, ErrorCategory
from http import HTTPStatus

REDIRECT_STATUS_CLASS: int = 3

logger = logging.getLogger(__name__)

MAX_REDIRECTS = 3
TOTAL_TIMEOUT_SECONDS = 15.0

ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}

UPSTREAM_FAILURE: Final = ("Could not fetch the image from its source", status.HTTP_502_BAD_GATEWAY)

FAILURE_RESPONSES: Final[dict[ErrorCategory, tuple[str, int]]] = {
    "invalid_url": ("Image URL must be a valid https URL", status.HTTP_400_BAD_REQUEST),
    "non_public": ("Image URL resolves to a disallowed address", status.HTTP_400_BAD_REQUEST),
    "dns_failure": ("Image host could not be resolved", status.HTTP_400_BAD_REQUEST),
    "redirect_refused": ("Image URL redirected too many times", status.HTTP_400_BAD_REQUEST),
}


class RemoteImageError(HTTPException):
    """A remote image could not be fetched, with a client-safe reason."""

    def __init__(self, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        """Build a 4xx carrying a reason that leaks nothing about internal topology.

        Args:
            detail: The client-safe reason.
            status_code: The HTTP status to answer with.
        """
        super().__init__(status_code=status_code, detail=detail)


def safe_client(
    *,
    max_redirects: int,
    max_bytes: int | None,
    deadline_seconds: float,
    clock: Clock = time.monotonic,
) -> httpx.Client:
    """Build the shared SSRF-safe client, loading httpx only when a fetch needs it.

    Args:
        max_redirects: The most redirect hops to follow.
        max_bytes: The response body cap, or None for no cap.
        deadline_seconds: The deadline for the whole request, redirects included.
        clock: The monotonic clock the deadline is measured against.

    Returns:
        The configured client.
    """
    from webbpulse.http.safe_client import safe_client as build_safe_client  # noqa: PLC0415

    return build_safe_client(
        max_redirects=max_redirects,
        max_bytes=max_bytes,
        deadline_seconds=deadline_seconds,
        clock=clock,
    )


def _too_large() -> RemoteImageError:
    """Build the 413 for an image over the upload size cap.

    Returns:
        The error naming the cap in megabytes.
    """
    return RemoteImageError(
        f"Image exceeds maximum size of {settings.MAX_IMAGE_SIZE_MB}MB",
        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    )


def remote_image_error(exc: httpx.HTTPError) -> RemoteImageError:
    """Map an error the safe client raised to the response the caller sees.

    Refused destinations and redirect chains are the caller's fault and answer
    400, an oversize body 413, and every upstream failure (timeouts, refused
    connections, TLS errors) 502.

    Args:
        exc: The error raised while fetching.

    Returns:
        The client-safe error to raise in its place.
    """
    from webbpulse.http.safe_client import classify  # noqa: PLC0415

    category = classify(exc)
    if category == "too_large":
        return _too_large()
    detail, status_code = FAILURE_RESPONSES.get(category, UPSTREAM_FAILURE)
    return RemoteImageError(detail, status_code=status_code)


def check_source_url(url: str) -> None:
    """Refuse a source URL whose shape is unsafe, before it is rewritten for fetching.

    The fetch URL is derived from the source URL and upgrades http to https,
    so the source URL itself must be checked for scheme, credentials and
    literal non-public hosts. Resolution is left to the fetch, which vets
    every hop it actually connects to.

    Args:
        url: The URL as the caller supplied it.

    Raises:
        RemoteImageError: The URL is not https or names a non-public literal host.
    """
    from webbpulse.http.safe_client import UnsafeDestination, parse_destination  # noqa: PLC0415

    try:
        parse_destination(url)
    except UnsafeDestination as exc:
        raise remote_image_error(exc) from exc


def _content_type_extension(content_type: str | None) -> str:
    """Map a response content type to an allowed image extension.

    Args:
        content_type: The response's Content-Type header, if any.

    Returns:
        The file extension for the content type.

    Raises:
        RemoteImageError: The content type is not an allowed image type.
    """
    base = (content_type or "").split(";")[0].strip().lower()
    extension = ALLOWED_CONTENT_TYPES.get(base)
    if extension is None:
        msg = f"Unsupported image content type: {base or 'unknown'}"
        raise RemoteImageError(msg)
    return extension


def _read_image(response: httpx.Response) -> tuple[bytes, str]:
    """Validate a final response and read its image body.

    Args:
        response: The streamed response after any redirects.

    Returns:
        The image bytes and the file extension for its content type.

    Raises:
        RemoteImageError: The response is a redirect with no destination, is
            not a 200, is not an allowed image type, or has an empty body.
        httpx.HTTPError: Reading the body failed or ran past the client's caps.
    """
    if response.status_code // 100 == REDIRECT_STATUS_CLASS:
        msg = "Image URL redirected without a destination"
        raise RemoteImageError(msg)
    if response.status_code != HTTPStatus.OK:
        msg = f"Image host returned status {response.status_code}"
        raise RemoteImageError(
            msg,
            status_code=status.HTTP_502_BAD_GATEWAY,
        )
    extension = _content_type_extension(response.headers.get("content-type"))
    content = response.read()
    if not content:
        msg = "Image host returned an empty body"
        raise RemoteImageError(msg)
    return content, extension


def fetch_remote_image(url: str) -> tuple[bytes, str]:
    """Fetch an image over https and return its bytes and file extension.

    Args:
        url: The https image URL to fetch.

    Returns:
        The image bytes and the file extension for its content type.

    Raises:
        RemoteImageError: The URL or any redirect hop is refused, the upstream
            fails, or the response is not an acceptable image.
    """
    import httpx  # noqa: PLC0415
    from webbpulse.http.safe_client import classify  # noqa: PLC0415

    with safe_client(
        max_redirects=MAX_REDIRECTS,
        max_bytes=settings.max_image_size_bytes,
        deadline_seconds=TOTAL_TIMEOUT_SECONDS,
    ) as client:
        try:
            with client.stream("GET", url) as response:
                return _read_image(response)
        except httpx.HTTPError as exc:
            logger.warning("Remote image fetch failed (%s): %s", classify(exc), exc)
            raise remote_image_error(exc) from exc
