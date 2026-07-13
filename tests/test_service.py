from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from articlex import service
from articlex.models import ResolveResult


class RecordingFetcher:
    created: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        self.created.append(kwargs)

    def close(self) -> None:
        pass


class StubResolver:
    last_providers: list[object] = []

    def __init__(self, *, providers: list[object]) -> None:
        self.providers = providers
        self.__class__.last_providers = providers

    def resolve(self, url: str) -> ResolveResult:
        return ResolveResult(
            ok=False,
            input_url=url,
            error_code="NO_COMPLETE_REPRESENTATION",
            error_message="not found",
        )


def public_dns(*_args: object, **_kwargs: object) -> list[tuple[object, ...]]:
    import socket

    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def test_authenticated_profile_is_not_used_for_unrelated_hosts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = tmp_path / "browser-profiles" / "ft"
    profile.mkdir(parents=True)
    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    service.resolve_url("https://example.com/story", no_cache=True, third_party=False)

    assert all(
        getattr(provider, "name", None) != "authenticated-browser"
        for provider in StubResolver.last_providers
    )


def test_default_provider_order_is_canonical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    service.resolve_url("https://example.com/story", no_cache=True)

    assert [getattr(provider, "name", None) for provider in StubResolver.last_providers] == [
        "direct",
        "jina-reader",
        "removepaywalls-proxy",
        "wayback",
        "archive-today",
    ]


def test_provider_filter_preserves_canonical_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        provider_names=["wayback", "direct", "jina-reader"],
    )

    assert [getattr(provider, "name", None) for provider in StubResolver.last_providers] == [
        "direct",
        "jina-reader",
        "wayback",
    ]


def test_no_third_party_uses_only_direct_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        third_party=False,
    )

    assert [getattr(provider, "name", None) for provider in StubResolver.last_providers] == [
        "direct"
    ]


def test_unavailable_authenticated_provider_returns_configuration_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://www.ft.com/story",
        no_cache=True,
        third_party=False,
        provider_names=["authenticated-browser"],
    )

    assert result.ok is False
    assert result.error_code == "UNKNOWN_PROVIDER"


def test_raw_cookie_environment_variable_is_never_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    RecordingFetcher.created = []
    monkeypatch.setenv("ARTICLEX_COOKIE", "session=publisher-secret")
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    service.resolve_url("https://example.com/story", no_cache=True, third_party=False)

    assert RecordingFetcher.created
    assert all("cookie_header" not in call for call in RecordingFetcher.created)
