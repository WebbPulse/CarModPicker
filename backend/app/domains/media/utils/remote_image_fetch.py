"""SSRF-hardened fetch of a caller-supplied remote image into memory."""

from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Optional
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, status
from webbpulse.identity.pinned_transport import PinnedAddressTransport

from app.common.core.config import settings

logger = logging.getLogger(__name__)

MAX_REDIRECTS = 3
CONNECT_TIMEOUT_SECONDS = 5.0
TOTAL_TIMEOUT_SECONDS = 15.0

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

NAT64_NETWORKS: tuple[ipaddress.IPv6Network, ...] = (
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
)
IPV4_COMPATIBLE_NETWORK = ipaddress.IPv6Network("::/96")

ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}


class RemoteImageError(HTTPException):
    """A remote image could not be fetched, with a client-safe reason."""

    def __init__(self, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        """Build a 4xx carrying a reason that leaks nothing about internal topology."""
        super().__init__(status_code=status_code, detail=detail)


def _low_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address:
    """Return the IPv4 address carried in the low 32 bits of an IPv6 address.

    Args:
        ip: The IPv6 address to read.

    Returns:
        The IPv4 address formed by its last four bytes.
    """
    return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    """Return every IPv4 address an IPv6 address carries inside it.

    Covers the IPv4-mapped, NAT64 (well-known and local-use), 6to4, Teredo
    (server and client) and deprecated IPv4-compatible forms.

    Args:
        ip: The IPv6 address to unwrap.

    Returns:
        The embedded IPv4 addresses, empty when the address carries none.
    """
    if ip.ipv4_mapped is not None:
        return [ip.ipv4_mapped]
    if any(ip in network for network in NAT64_NETWORKS):
        return [_low_ipv4(ip)]
    if ip.sixtofour is not None:
        return [ip.sixtofour]
    if ip.teredo is not None:
        server, client = ip.teredo
        return [server, client]
    if ip in IPV4_COMPATIBLE_NETWORK and int(ip) > 1:
        return [_low_ipv4(ip)]
    return []


def _is_blocked_ip(ip: IPAddress) -> bool:
    """Report whether an address is anything but a routable public destination.

    An IPv6 address carrying an IPv4 address is blocked when any carried
    address is blocked, and the outer address must still be public itself.

    Args:
        ip: The address to judge.

    Returns:
        True when the address must not be fetched from.
    """
    if isinstance(ip, ipaddress.IPv6Address) and any(_is_blocked_ip(inner) for inner in _embedded_ipv4(ip)):
        return True
    if not ip.is_global:
        return True
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)


def _resolve_host(host: str) -> list[IPAddress]:
    """Resolve a hostname to every address it answers with.

    Args:
        host: The hostname to resolve.

    Returns:
        Every address the resolver answered with.

    Raises:
        RemoteImageError: The host does not resolve to any address.
    """
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise RemoteImageError("Image host could not be resolved")
    addresses: list[IPAddress] = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    if not addresses:
        raise RemoteImageError("Image host could not be resolved")
    return addresses


def vet_url(url: str) -> list[str]:
    """Resolve a URL's host once and return its addresses if every one is public.

    Only https is accepted, and every resolved address must be public, not
    merely the first, since any of them may be the one connected to. The
    returned addresses are the only ones a fetch may connect to.

    Args:
        url: The absolute URL to check.

    Returns:
        The approved IP addresses as strings, never empty.

    Raises:
        RemoteImageError: The URL is not https, has no host, does not resolve,
            or resolves to any non-public address.
    """
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise RemoteImageError("Image URL must use https")
    host = parsed.hostname
    if not host:
        raise RemoteImageError("Image URL has no host")

    try:
        addresses: list[IPAddress] = [ipaddress.ip_address(host)]
    except ValueError:
        addresses = _resolve_host(host)

    if any(_is_blocked_ip(address) for address in addresses):
        raise RemoteImageError("Image URL resolves to a disallowed address")
    return [str(address) for address in addresses]


def assert_url_is_fetchable(url: str) -> None:
    """Reject anything but https pointing at a public address.

    Args:
        url: The absolute URL to check.

    Raises:
        RemoteImageError: The URL fails `vet_url`.
    """
    vet_url(url)


def _transport_for_host(host: str) -> httpx.BaseTransport:
    """Build the connection transport for one host behind the pinning layer.

    Args:
        host: The original hostname the transport will serve.

    Returns:
        A verified HTTPS transport with retries off.
    """
    return httpx.HTTPTransport(verify=True, retries=0)


def _content_type_extension(content_type: Optional[str]) -> str:
    """Map a response content type to an allowed image extension, or raise a 400."""
    base = (content_type or "").split(";")[0].strip().lower()
    extension = ALLOWED_CONTENT_TYPES.get(base)
    if extension is None:
        raise RemoteImageError(f"Unsupported image content type: {base or 'unknown'}")
    return extension


def fetch_remote_image(url: str) -> tuple[bytes, str]:
    """Fetch an image over https and return its bytes and file extension.

    Each hop's host is resolved once by `vet_url` inside a pinned transport,
    and the connection goes to an approved address with the original Host
    header and TLS server name, so a second DNS answer cannot redirect it.
    Redirects are followed manually so every hop is re-resolved, re-checked
    and re-pinned, and the body streams against the upload size cap.

    Args:
        url: The https image URL to fetch.

    Returns:
        The image bytes and the file extension for its content type.

    Raises:
        RemoteImageError: The URL or any redirect hop is refused, the upstream
            fails, or the response is not an acceptable image.
    """
    max_bytes = settings.max_image_size_bytes
    current_url = url
    timeout = httpx.Timeout(TOTAL_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)

    transport = PinnedAddressTransport(vet_url, transport_for_host=_transport_for_host)

    with httpx.Client(transport=transport, follow_redirects=False, trust_env=False, timeout=timeout) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                with client.stream("GET", current_url) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise RemoteImageError("Image URL redirected without a destination")
                        current_url = str(httpx.URL(current_url).join(location))
                        continue

                    if response.status_code != 200:
                        raise RemoteImageError(
                            f"Image host returned status {response.status_code}",
                            status_code=status.HTTP_502_BAD_GATEWAY,
                        )

                    extension = _content_type_extension(response.headers.get("content-type"))

                    declared = response.headers.get("content-length")
                    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
                        raise RemoteImageError(
                            f"Image exceeds maximum size of {settings.MAX_IMAGE_SIZE_MB}MB",
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        )

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > max_bytes:
                            raise RemoteImageError(
                                f"Image exceeds maximum size of {settings.MAX_IMAGE_SIZE_MB}MB",
                                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            )
                        chunks.append(chunk)

                    content = b"".join(chunks)
                    if not content:
                        raise RemoteImageError("Image host returned an empty body")
                    return content, extension
            except httpx.HTTPError as exc:
                logger.warning("Remote image fetch failed: %s", exc)
                raise RemoteImageError(
                    "Could not fetch the image from its source",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                )

    raise RemoteImageError("Image URL redirected too many times")
