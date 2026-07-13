from __future__ import annotations

import socket

import httpx
import pytest

from articlex.errors import BodyTooLargeError, InvalidURLError
from articlex.fetch import HttpFetcher


def public_dns(*_args: object, **_kwargs: object) -> list[tuple[object, ...]]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def fetcher_with(handler: httpx.MockTransport, **kwargs: object) -> HttpFetcher:
    fetcher = HttpFetcher(**kwargs)
    fetcher.client.close()
    fetcher.client = httpx.Client(transport=handler, follow_redirects=False)
    return fetcher


def test_fetcher_drops_raw_cookie_header_on_cross_origin_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers.get("cookie")))
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"Location": "https://example.org/final"})
        return httpx.Response(200, text="complete")

    fetcher = fetcher_with(
        httpx.MockTransport(handler),
        cookie_header="session=secret",
    )
    try:
        fetcher.get("https://example.com/story", send_cookie_header=True)
    finally:
        fetcher.close()
    assert seen == [("example.com", "session=secret"), ("example.org", None)]


def test_fetcher_never_sends_raw_cookie_header_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("cookie"))
        return httpx.Response(200, text="complete")

    fetcher = fetcher_with(
        httpx.MockTransport(handler),
        cookie_header="session=secret",
    )
    try:
        fetcher.get("https://example.com/story")
    finally:
        fetcher.close()
    assert seen == [None]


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
