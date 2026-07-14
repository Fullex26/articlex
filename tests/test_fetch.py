from __future__ import annotations

import socket
from pathlib import Path

import httpx
import pytest

from articlex.errors import BodyTooLargeError, InvalidURLError
from articlex.fetch import HttpFetcher, _PinnedTransport


def public_dns(*_args: object, **_kwargs: object) -> list[tuple[object, ...]]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def fetcher_with(handler: httpx.MockTransport, **kwargs: object) -> HttpFetcher:
    fetcher = HttpFetcher(**kwargs)
    fetcher.client.close()
    fetcher.client = httpx.Client(transport=handler, follow_redirects=False)
    return fetcher


def test_pinned_transport_connects_to_validated_ip_and_preserves_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    observed: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        observed["host"] = request.headers.get("host")
        observed["sni"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, text="ok")

    transport = _PinnedTransport(inner=httpx.MockTransport(handler))
    with httpx.Client(transport=transport) as client:
        response = client.get("https://example.com/story")

    assert response.url == httpx.URL("https://example.com/story")
    assert observed == {
        "url": "https://93.184.216.34/story",
        "host": "example.com",
        "sni": "example.com",
    }


def test_pinned_transport_separates_pools_for_hosts_sharing_an_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    created: list[httpx.MockTransport] = []

    def factory() -> httpx.BaseTransport:
        transport = httpx.MockTransport(lambda _request: httpx.Response(200, text="ok"))
        created.append(transport)
        return transport

    transport = _PinnedTransport(transport_factory=factory)
    with httpx.Client(transport=transport) as client:
        client.get("https://example.com/story")
        client.get("https://example.org/story")
        client.get("https://example.com/other")

    assert len(created) == 2


def test_pinned_transport_falls_back_to_next_validated_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def multi_address_dns(*_args: object, **_kwargs: object) -> list[tuple[object, ...]]:
        return [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:2800:220:1:248:1893:25c8:1946", 443, 0, 0),
            ),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", multi_address_dns)
    calls = 0

    def factory() -> httpx.BaseTransport:
        nonlocal calls
        calls += 1
        if calls == 1:

            def unreachable(request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("unreachable", request=request)

            return httpx.MockTransport(unreachable)
        return httpx.MockTransport(lambda _request: httpx.Response(200, text="ok"))

    transport = _PinnedTransport(transport_factory=factory)
    with httpx.Client(transport=transport) as client:
        response = client.get("https://example.com/story")

    assert response.status_code == 200
    assert calls == 2


def test_pinned_transport_rejects_rebinding_to_private_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def rebinding_dns(*_args: object, **_kwargs: object) -> list[tuple[object, ...]]:
        nonlocal calls
        calls += 1
        address = "93.184.216.34" if calls == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    monkeypatch.setattr(socket, "getaddrinfo", rebinding_dns)
    transport = _PinnedTransport(inner=httpx.MockTransport(lambda _request: httpx.Response(200)))
    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(InvalidURLError, match="non-public"),
    ):
        client.get("https://example.com/story")


def test_secure_cookie_file_attribute_is_preserved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\nexample.com\tFALSE\t/\tTRUE\t2147483647\tsession\tsecret\n"
    )
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.scheme, request.headers.get("cookie")))
        return httpx.Response(200, text="ok")

    fetcher = HttpFetcher()
    fetcher.client.close()
    fetcher.client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher._load_cookie_file(cookie_file)
    try:
        fetcher.get("http://example.com/story", retries=0)
        fetcher.get("https://example.com/story", retries=0)
    finally:
        fetcher.close()

    assert seen == [("http", None), ("https", "session=secret")]


def test_domain_scoped_cookie_is_not_sent_on_cross_origin_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers.get("cookie")))
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"Location": "https://example.org/final"})
        return httpx.Response(200, text="complete")

    fetcher = fetcher_with(httpx.MockTransport(handler))
    fetcher.client.cookies.set("session", "secret", domain="example.com", path="/")
    try:
        fetcher.get("https://example.com/story")
    finally:
        fetcher.close()
    assert seen == [("example.com", "session=secret"), ("example.org", None)]


def test_fetcher_revalidates_redirect_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"})

    fetcher = fetcher_with(httpx.MockTransport(handler))
    try:
        with pytest.raises(InvalidURLError):
            fetcher.get("https://example.com/story")
    finally:
        fetcher.close()


def test_fetcher_enforces_body_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"0123456789")

    fetcher = fetcher_with(httpx.MockTransport(handler), max_bytes=5)
    try:
        with pytest.raises(BodyTooLargeError):
            fetcher.get("https://example.com/story", retries=0)
    finally:
        fetcher.close()
