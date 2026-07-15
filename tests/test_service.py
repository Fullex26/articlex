from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from articlex import service
from articlex.errors import RetrievalError
from articlex.evidence import EvidenceArchive
from articlex.models import Article, Attempt, ResolveResult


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


def test_archive_hit_does_not_bypass_unknown_provider_validation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    stored_result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Archived public article",
            markdown="word " * 200,
            source_url="https://example.com/story",
            canonical_url="https://example.com/canonical-story",
            word_count=200,
            completeness="full",
        ),
    )
    EvidenceArchive(
        tmp_path / "evidence",
        now=lambda: "2026-07-15T00:00:00+00:00",
    ).store(stored_result)

    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        third_party=False,
        provider_names=["direct", "unknown-provider"],
    )

    assert result.ok is False
    assert result.error_code == "UNKNOWN_PROVIDER"


def test_evidence_archive_hit_skips_network_retrieval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    stored_result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Archived public article",
            markdown="word " * 200,
            source_url="https://example.com/story",
            canonical_url="https://example.com/canonical-story",
            word_count=200,
            completeness="full",
        ),
        attempts=[Attempt(provider="direct", status="success", http_status=200)],
    )
    EvidenceArchive(
        tmp_path / "evidence",
        now=lambda: "2026-07-15T00:00:00+00:00",
    ).store(stored_result)

    class ForbiddenFetcher:
        def __init__(self, **_kwargs: object) -> None:
            raise AssertionError("network retrieval must not be constructed on an archive hit")

    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(service, "HttpFetcher", ForbiddenFetcher)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        third_party=False,
    )

    assert result.ok is True
    assert result.cached is True
    assert result.provider == "direct"
    assert result.attempts[0].provider == "evidence-archive"
    assert result.attempts[0].status == "cache_hit"
    assert result.article is not None
    assert result.article.title == "Archived public article"


def test_evidence_write_failure_does_not_hide_successful_resolution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    resolved = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Fresh public article",
            markdown="word " * 200,
            source_url="https://example.com/story",
            canonical_url="https://example.com/canonical-story",
            word_count=200,
            completeness="full",
        ),
    )

    class SuccessfulResolver:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def resolve(self, _url: str) -> ResolveResult:
            return resolved

    class FailingEvidenceArchive:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def load(self, *_args: object, **_kwargs: object) -> None:
            return None

        def store(self, *_args: object, **_kwargs: object) -> None:
            raise OSError("disk unavailable")

    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(service, "EvidenceArchive", FailingEvidenceArchive)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", SuccessfulResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        third_party=False,
    )

    assert result is resolved
    assert result.ok is True


def test_successful_anonymous_resolution_is_saved_to_evidence_archive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    resolved = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Fresh public article",
            markdown="word " * 200,
            source_url="https://example.com/story",
            canonical_url="https://example.com/canonical-story",
            word_count=200,
            completeness="full",
        ),
    )

    class SuccessfulResolver:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def resolve(self, _url: str) -> ResolveResult:
            return resolved

    monkeypatch.setattr(service, "articlex_home", lambda: tmp_path)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", SuccessfulResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        no_cache=True,
        third_party=False,
    )

    assert result is resolved
    stored = EvidenceArchive(tmp_path / "evidence", now=lambda: "unused").load(
        "https://example.com/story"
    )
    assert stored is not None
    assert stored.article.title == "Fresh public article"


def test_authenticated_request_bypasses_evidence_archive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n")

    class ForbiddenEvidenceArchive:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("authenticated requests must not access evidence storage")

    monkeypatch.setattr(service, "EvidenceArchive", ForbiddenEvidenceArchive)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        cookie_file=cookie_file,
        no_cache=True,
        third_party=False,
    )

    assert result.ok is False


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


def test_filtered_public_provider_can_use_cache_when_cookie_is_configured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n")
    cached_result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="jina-reader",
        article=Article(
            title="Cached public result",
            markdown="word " * 200,
            source_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )

    class HitCache:
        def load(self, *_args: object) -> ResolveResult:
            return cached_result

        def store(self, *_args: object) -> None:
            pass

    RecordingFetcher.created = []
    monkeypatch.setattr(service, "ResultCache", HitCache)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        cookie_file=cookie_file,
        provider_names=["jina-reader"],
    )

    assert result is cached_result
    assert RecordingFetcher.created == []


def test_cookie_authenticated_retrieval_bypasses_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n")

    class ForbiddenCache:
        def load(self, *_args: object) -> ResolveResult:
            raise AssertionError("authenticated cache lookup is forbidden")

        def store(self, *_args: object) -> None:
            raise AssertionError("authenticated cache store is forbidden")

    RecordingFetcher.created = []
    monkeypatch.setattr(service, "ResultCache", ForbiddenCache)
    monkeypatch.setattr(service, "HttpFetcher", RecordingFetcher)
    monkeypatch.setattr(service, "Resolver", StubResolver)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    result = service.resolve_url(
        "https://example.com/story",
        cookie_file=cookie_file,
        third_party=False,
    )

    assert result.ok is False


def test_invalid_explicit_cookie_path_is_not_bypassed_by_cache_hit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cached_result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Cached",
            markdown="word " * 200,
            source_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )

    class HitCache:
        def load(self, *_args: object) -> ResolveResult:
            return cached_result

        def store(self, *_args: object) -> None:
            pass

    monkeypatch.setattr(service, "ResultCache", HitCache)
    monkeypatch.setattr(socket, "getaddrinfo", public_dns)

    with pytest.raises(RetrievalError, match="cookie file does not exist"):
        service.resolve_url(
            "https://example.com/story",
            cookie_file=tmp_path / "missing.cookies",
        )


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
