from __future__ import annotations

import socket

import pytest

from articlex.errors import InvalidURLError
from articlex.urls import normalize_url, validate_public_url


def test_normalize_url_preserves_query_and_strips_fragment() -> None:
    value = normalize_url("https://Example.COM/story?utm_source=newsletter&id=42#comments")
    assert value == "https://example.com/story?utm_source=newsletter&id=42"


def test_normalize_url_preserves_order_duplicates_and_encoding() -> None:
    value = normalize_url("HTTPS://Example.COM:443/a?x=1&x=2&sig=a%2Fb#fragment")
    assert value == "https://example.com/a?x=1&x=2&sig=a%2Fb"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/a%zz",
        "https://example.com\\@127.0.0.1/",
        "https://example.com/a b",
        "http://[",
    ],
)
def test_normalize_url_rejects_ambiguous_or_malformed_urls(url: str) -> None:
    with pytest.raises(InvalidURLError):
        normalize_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/admin",
        "http://[::1]/",
        "http://user:password@example.com/",
        "https://localhost/private",
    ],
)
def test_validate_public_url_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(InvalidURLError):
        validate_public_url(url)


def test_validate_public_url_rejects_dns_to_private_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 443))],
    )
    with pytest.raises(InvalidURLError, match="private"):
        validate_public_url("https://apparently-public.example/story")
