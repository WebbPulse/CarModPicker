"""SSRF guards on the server side image fetch.

These are the cases the browser used to make impossible by refusing the fetch
outright. Now that the server performs it, each one has to be refused here,
by `webbpulse.http.safe_client` underneath `fetch_remote_image`.
"""

from __future__ import annotations

import functools
import io
from collections.abc import Callable, Iterator, Sequence

import httpx
import pytest
from webbpulse.http import safe_client as safe_client_module
from webbpulse.http.safe_client import DeadlineExceeded, ResponseTooLarge, UnsafeDestination

from app.common.core.config import settings
from app.domains.media.utils import remote_image_fetch
from app.domains.media.utils.remote_image_fetch import (
    ALLOWED_CONTENT_TYPES,
    MAX_REDIRECTS,
    RemoteImageError,
    check_source_url,
    fetch_remote_image,
    remote_image_error,
)

PUBLIC_IP = "93.184.216.34"

type Handler = Callable[[httpx.Request], httpx.Response]

NON_PUBLIC_LITERALS = [
    "127.0.0.1",
    "10.0.0.5",
    "192.168.1.1",
    "172.16.0.1",
    "169.254.169.254",
    "0.0.0.0",  # noqa: S104
    "[::1]",
    "[fe80::1]",
    "[::ffff:127.0.0.1]",
    "[::ffff:169.254.169.254]",
]

EMBEDDED_IPV4_FORMS = [
    "::ffff:169.254.169.254",
    "::ffff:127.0.0.1",
    "64:ff9b::a9fe:a9fe",
    "64:ff9b::7f00:1",
    "64:ff9b:1::a00:5",
    "2002:a9fe:a9fe::1",
    "2002:7f00:1::1",
    "2001:0:4136:e378:8000:63bf:80ff:fffe",
    "2001:0:a9fe:a9fe:8000:63bf:3fd:fefe",
    "::a9fe:a9fe",
]

NON_PUBLIC_RESOLUTIONS = ["127.0.0.1", "10.1.2.3", "169.254.169.254", "fe80::1", *EMBEDDED_IPV4_FORMS]


def image_response(content: bytes = b"\xff\xd8\xff\xe0fake", content_type: str = "image/jpeg") -> httpx.Response:
    """A plain 200 carrying image bytes.

    Args:
        content: The body.
        content_type: The Content-Type header.

    Returns:
        The response.
    """
    return httpx.Response(200, content=content, headers={"content-type": content_type})


def never_connect(request: httpx.Request) -> httpx.Response:
    """A handler that fails the test if the guard lets any request through.

    Args:
        request: The request that reached the network.

    Raises:
        AssertionError: Always.
    """
    msg = f"guard let a request through to {request.url}"
    raise AssertionError(msg)


class Upstream:
    """The network under the safe client: a stub resolver and a mock connection layer.

    Attributes:
        answers: Per host resolver answers; unnamed hosts resolve to `PUBLIC_IP`.
        handler: Answers every request that reaches the connection layer.
        connected: Every request that reached the connection layer, in order.
        lookups: Every host name the resolver was asked for, in order.
    """

    def __init__(self) -> None:
        """Start with every host public and every request answered with an image."""
        self.answers: dict[str, Callable[[], Sequence[str]]] = {}
        self.handler: Handler = lambda request: image_response()
        self.connected: list[httpx.Request] = []
        self.lookups: list[str] = []

    def resolve_to(self, host: str, *addresses: str) -> None:
        """Make a host resolve to fixed addresses.

        Args:
            host: The host name.
            *addresses: Its answers.
        """
        self.answers[host] = lambda: list(addresses)

    def resolve(self, host: str, port: int) -> Sequence[str]:
        """Answer a lookup the way the system resolver would.

        Args:
            host: The host name.
            port: The port the connection will use.

        Returns:
            The host's addresses.

        Raises:
            OSError: The host was set to fail resolution.
        """
        self.lookups.append(host)
        answer = self.answers.get(host)
        return answer() if answer is not None else [PUBLIC_IP]

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Record a request that reached the network and answer it.

        Args:
            request: The pinned request.

        Returns:
            The handler's response.
        """
        self.connected.append(request)
        return self.handler(request)


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Upstream:
    """Run `fetch_remote_image` against a stub network, keeping every cap it sets.

    Args:
        monkeypatch: Swaps the module's `safe_client` for one bound to the stub.

    Returns:
        The stub network.
    """
    network = Upstream()
    monkeypatch.setattr(
        remote_image_fetch,
        "safe_client",
        functools.partial(
            safe_client_module.safe_client,
            resolver=network.resolve,
            transport_for_host=lambda host: httpx.MockTransport(network.handle),
        ),
    )
    return network


class TestSourceUrlGuard:
    """`check_source_url` refuses an unsafe source URL before it is rewritten to https."""

    def test_http_scheme_rejected(self) -> None:
        """A plain http URL is refused, naming https in the detail."""
        with pytest.raises(RemoteImageError) as exc:
            check_source_url("http://example.com/a.jpg")
        assert exc.value.status_code == 400
        assert "https" in str(exc.value.detail)

    @pytest.mark.parametrize(
        "scheme_url", ["file:///etc/passwd", "ftp://example.com/a.jpg", "data:image/png;base64,AA", "https:///a.jpg"]
    )
    def test_other_schemes_and_hostless_urls_rejected(self, scheme_url: str) -> None:
        """file, ftp and data URLs and a URL with no host are all refused."""
        with pytest.raises(RemoteImageError) as exc:
            check_source_url(scheme_url)
        assert exc.value.status_code == 400

    def test_credentials_rejected(self) -> None:
        """A URL carrying credentials is refused."""
        with pytest.raises(RemoteImageError):
            check_source_url("https://user:pass@cdn.example.com/a.jpg")

    @pytest.mark.parametrize("host", NON_PUBLIC_LITERALS)
    def test_non_public_literals_rejected(self, host: str) -> None:
        """Literal private, loopback and link-local hosts are refused as disallowed addresses."""
        with pytest.raises(RemoteImageError) as exc:
            check_source_url(f"https://{host}/a.jpg")
        assert "disallowed address" in str(exc.value.detail)

    @pytest.mark.parametrize("address", EMBEDDED_IPV4_FORMS)
    def test_embedded_ipv4_literals_rejected(self, address: str) -> None:
        """Mapped, NAT64, 6to4, Teredo and compatible forms of a non-public v4 are refused."""
        with pytest.raises(RemoteImageError) as exc:
            check_source_url(f"https://[{address}]/a.jpg")
        assert "disallowed address" in str(exc.value.detail)

    def test_public_https_url_allowed(self) -> None:
        """A public https URL passes without raising."""
        check_source_url("https://cdn.example.com/a.jpg")


class TestDestinationGuard:
    """`fetch_remote_image` never connects to anything but a public https address."""

    @pytest.mark.parametrize("host", NON_PUBLIC_LITERALS)
    def test_non_public_literal_never_connects(self, upstream: Upstream, host: str) -> None:
        """A private, loopback or link-local literal target is refused before any request is sent."""
        upstream.handler = never_connect
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image(f"https://{host}/latest/meta-data/")
        assert exc.value.status_code == 400
        assert "disallowed address" in str(exc.value.detail)

    @pytest.mark.parametrize("address", NON_PUBLIC_RESOLUTIONS)
    def test_hostname_resolving_non_public_never_connects(self, upstream: Upstream, address: str) -> None:
        """A public looking host whose answer is private, loopback, link-local or embeds one is refused."""
        upstream.resolve_to("evil.example.com", address)
        upstream.handler = never_connect
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://evil.example.com/a.jpg")
        assert "disallowed address" in str(exc.value.detail)

    def test_one_non_public_answer_refuses_the_host(self, upstream: Upstream) -> None:
        """A host mixing a public answer with a private one is refused outright."""
        upstream.resolve_to("mixed.example.com", PUBLIC_IP, "10.0.0.1")
        upstream.handler = never_connect
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://mixed.example.com/a.jpg")
        assert "disallowed address" in str(exc.value.detail)

    def test_unresolvable_host_rejected(self, upstream: Upstream) -> None:
        """A host that fails DNS resolution is refused rather than fetched."""

        def fail() -> Sequence[str]:
            msg = "nope"
            raise OSError(msg)

        upstream.answers["nowhere.example.com"] = fail
        upstream.handler = never_connect
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://nowhere.example.com/a.jpg")
        assert exc.value.status_code == 400
        assert "resolved" in str(exc.value.detail)

    def test_http_url_never_connects(self, upstream: Upstream) -> None:
        """A plain http URL is refused before any request is sent."""
        upstream.handler = never_connect
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("http://cdn.example.com/a.jpg")
        assert exc.value.status_code == 400
        assert "https" in str(exc.value.detail)

    def test_rebinding_second_answer_never_reached(self, upstream: Upstream) -> None:
        """A host answering public then private is fetched from the checked public address only."""
        answers = iter([PUBLIC_IP, "127.0.0.1", "127.0.0.1"])
        upstream.answers["rebind.example.com"] = lambda: [next(answers)]
        fetch_remote_image("https://rebind.example.com/a.jpg")
        assert upstream.lookups == ["rebind.example.com"]
        assert [request.url.host for request in upstream.connected] == [PUBLIC_IP]
        assert upstream.connected[0].headers["host"] == "rebind.example.com"
        assert upstream.connected[0].extensions["sni_hostname"] == "rebind.example.com"


class TestRedirects:
    """Redirects are followed only to public https hosts, each hop re-resolved and pinned."""

    def test_redirect_to_public_followed(self, upstream: Upstream) -> None:
        """A redirect to another public https host is followed to the image."""
        upstream.handler = lambda request: (
            httpx.Response(302, headers={"location": "https://cdn2.example.com/final.jpg"})
            if request.url.path == "/start.jpg"
            else image_response()
        )
        content, extension = fetch_remote_image("https://cdn.example.com/start.jpg")
        assert extension == "jpg"
        assert content

    @pytest.mark.parametrize(
        "location",
        [
            "https://10.0.0.5/secret.jpg",
            "https://127.0.0.1/secret.jpg",
            "https://169.254.169.254/latest/meta-data/iam/security-credentials/",
            "https://[::ffff:169.254.169.254]/latest/meta-data/",
            "https://[fe80::1]/a.jpg",
        ],
    )
    def test_redirect_to_non_public_literal_not_followed(self, upstream: Upstream, location: str) -> None:
        """A redirect to a private, loopback or link-local literal is refused without connecting to it."""
        upstream.handler = lambda request: httpx.Response(302, headers={"location": location})
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert "disallowed address" in str(exc.value.detail)
        assert [request.headers["host"] for request in upstream.connected] == ["cdn.example.com"]

    def test_redirect_to_host_resolving_private_not_followed(self, upstream: Upstream) -> None:
        """A redirect to a host name that resolves private is refused before connecting."""
        upstream.resolve_to("inner.example.com", "10.0.0.7")
        upstream.handler = lambda request: httpx.Response(302, headers={"location": "https://inner.example.com/x.jpg"})
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert "disallowed address" in str(exc.value.detail)
        assert [request.headers["host"] for request in upstream.connected] == ["cdn.example.com"]

    def test_redirect_to_http_not_followed(self, upstream: Upstream) -> None:
        """A redirect downgrading to http is refused without connecting over http."""
        upstream.handler = lambda request: (
            httpx.Response(302, headers={"location": "http://cdn.example.com/a.jpg"})
            if request.url.scheme == "https"
            else image_response()
        )
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert "https" in str(exc.value.detail)
        assert [request.url.scheme for request in upstream.connected] == ["https"]

    def test_redirect_loop_gives_up(self, upstream: Upstream) -> None:
        """An endless redirect chain stops after MAX_REDIRECTS hops."""
        upstream.handler = lambda request: httpx.Response(
            302, headers={"location": f"https://cdn.example.com/{len(upstream.connected)}.jpg"}
        )
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert exc.value.status_code == 400
        assert "too many times" in str(exc.value.detail)
        assert len(upstream.connected) == MAX_REDIRECTS + 1

    def test_redirect_without_location_rejected(self, upstream: Upstream) -> None:
        """A 302 carrying no location header is refused."""
        upstream.handler = lambda request: httpx.Response(302)
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert "without a destination" in str(exc.value.detail)

    def test_redirect_hop_is_resolved_and_pinned(self, upstream: Upstream) -> None:
        """Each redirect hop connects to that hop's own checked address under its own hostname."""
        upstream.resolve_to("cdn2.example.com", "93.184.216.35")
        upstream.handler = lambda request: (
            httpx.Response(302, headers={"location": "https://cdn2.example.com/final.jpg"})
            if request.url.path == "/start.jpg"
            else image_response()
        )
        fetch_remote_image("https://cdn.example.com/start.jpg")
        assert upstream.lookups == ["cdn.example.com", "cdn2.example.com"]
        assert [(r.url.host, r.headers["host"]) for r in upstream.connected] == [
            (PUBLIC_IP, "cdn.example.com"),
            ("93.184.216.35", "cdn2.example.com"),
        ]

    def test_relative_redirect_keeps_original_host(self, upstream: Upstream) -> None:
        """A relative Location resolves against the hostname, not the pinned address."""
        upstream.handler = lambda request: (
            httpx.Response(302, headers={"location": "/final.jpg"})
            if request.url.path == "/start.jpg"
            else image_response()
        )
        fetch_remote_image("https://cdn.example.com/start.jpg")
        assert [r.headers["host"] for r in upstream.connected] == ["cdn.example.com", "cdn.example.com"]
        assert upstream.connected[1].extensions["sni_hostname"] == "cdn.example.com"


class TestResponses:
    """The fetched response: content types, size cap, empty bodies and upstream failures."""

    def test_fetches_public_image(self, upstream: Upstream) -> None:
        """A public https image is returned with its bytes and jpg extension."""
        content, extension = fetch_remote_image("https://cdn.example.com/a.jpg")
        assert content == b"\xff\xd8\xff\xe0fake"
        assert extension == "jpg"

    @pytest.mark.parametrize(("content_type", "expected"), sorted(ALLOWED_CONTENT_TYPES.items()))
    def test_allowed_content_types(self, upstream: Upstream, content_type: str, expected: str) -> None:
        """Each allowed content type maps to its expected file extension."""
        upstream.handler = lambda request: image_response(content_type=content_type)
        _, extension = fetch_remote_image("https://cdn.example.com/a")
        assert extension == expected

    @pytest.mark.parametrize("content_type", ["text/html", "application/json", "image/svg+xml", "application/pdf", ""])
    def test_wrong_content_type_rejected(self, upstream: Upstream, content_type: str) -> None:
        """Non image and svg content types are refused with a 400."""
        upstream.handler = lambda request: image_response(content_type=content_type)
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a")
        assert exc.value.status_code == 400
        assert "content type" in str(exc.value.detail)

    def test_oversize_by_declared_length_rejected(self, upstream: Upstream) -> None:
        """A content-length over the cap is refused with a 413 before the body is read."""
        too_big = settings.max_image_size_bytes + 1
        upstream.handler = lambda request: httpx.Response(
            200, content=b"x", headers={"content-type": "image/png", "content-length": str(too_big)}
        )
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.png")
        assert exc.value.status_code == 413

    def test_oversize_body_rejected_while_streaming(self, upstream: Upstream) -> None:
        """A body that exceeds the cap mid stream is refused with a 413."""
        over = settings.max_image_size_bytes + 1024

        def chunks() -> Iterator[bytes]:
            sent = 0
            while sent < over:
                block = b"x" * 65536
                sent += len(block)
                yield block

        upstream.handler = lambda request: httpx.Response(200, content=chunks(), headers={"content-type": "image/png"})
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.png")
        assert exc.value.status_code == 413

    def test_empty_body_rejected(self, upstream: Upstream) -> None:
        """A 200 carrying no bytes is refused as empty."""
        upstream.handler = lambda request: image_response(content=b"")
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert "empty" in str(exc.value.detail)

    def test_non_200_rejected(self, upstream: Upstream) -> None:
        """A non 200 upstream response surfaces as a 502."""
        upstream.handler = lambda request: httpx.Response(404, content=b"no")
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert exc.value.status_code == 502

    @pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
    def test_transport_error_rejected(self, upstream: Upstream, error: type[httpx.TransportError]) -> None:
        """A connection failure or upstream timeout surfaces as a 502."""

        def handler(request: httpx.Request) -> httpx.Response:
            msg = "upstream failed"
            raise error(msg, request=request)

        upstream.handler = handler
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert exc.value.status_code == 502
        assert "Could not fetch" in str(exc.value.detail)


class TestErrorMapping:
    """`remote_image_error` maps each safe client failure to the response the caller saw before."""

    @pytest.mark.parametrize(
        ("error", "status_code", "detail"),
        [
            (UnsafeDestination("x", category="invalid_url"), 400, "valid https URL"),
            (UnsafeDestination("x", category="non_public"), 400, "disallowed address"),
            (UnsafeDestination("x", category="dns_failure"), 400, "could not be resolved"),
            (httpx.TooManyRedirects("x"), 400, "redirected too many times"),
            (ResponseTooLarge("x"), 413, f"maximum size of {settings.MAX_IMAGE_SIZE_MB}MB"),
            (DeadlineExceeded("x"), 502, "Could not fetch the image"),
            (httpx.ReadTimeout("x"), 502, "Could not fetch the image"),
            (httpx.ConnectError("x"), 502, "Could not fetch the image"),
            (httpx.RemoteProtocolError("x"), 502, "Could not fetch the image"),
        ],
    )
    def test_maps_to_remote_image_error(self, error: httpx.HTTPError, status_code: int, detail: str) -> None:
        """Each failure category answers its status with a client-safe detail."""
        mapped = remote_image_error(error)
        assert isinstance(mapped, RemoteImageError)
        assert mapped.status_code == status_code
        assert detail in str(mapped.detail)

    def test_deadline_from_fetch_maps_to_502(self, upstream: Upstream, monkeypatch: pytest.MonkeyPatch) -> None:
        """A fetch that runs past its deadline is cut short and surfaces as a 502."""
        ticks = iter([0.0, 0.0, 1000.0, 1000.0, 1000.0, 1000.0])
        monkeypatch.setattr(
            remote_image_fetch,
            "safe_client",
            functools.partial(remote_image_fetch.safe_client, clock=lambda: next(ticks, 1000.0)),
        )
        with pytest.raises(RemoteImageError) as exc:
            fetch_remote_image("https://cdn.example.com/a.jpg")
        assert exc.value.status_code == 502


def real_png_bytes() -> bytes:
    """A small valid PNG, for the route level tests that reach Pillow.

    Returns:
        The PNG bytes.
    """
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), color="blue").save(buffer, format="PNG")
    return buffer.getvalue()
