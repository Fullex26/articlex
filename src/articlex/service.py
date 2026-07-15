"""Application service that wires validation, providers, resolver, and cache."""

from __future__ import annotations

import os
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from articlex.cache import CachePolicy, ResultCache, articlex_home
from articlex.errors import ConfigurationError, RetrievalError
from articlex.evidence import EvidenceArchive, EvidencePolicy, RetentionEligibility
from articlex.fetch import HttpFetcher
from articlex.models import Attempt, EvidenceSnapshot, ResolveResult
from articlex.providers import (
    ArchiveTodayProvider,
    BrowserProfileProvider,
    DirectProvider,
    JinaProvider,
    Provider,
    RemovePaywallsProvider,
    WaybackProvider,
)
from articlex.resolver import Resolver
from articlex.urls import validate_public_url


def _now_utc() -> str:
    return datetime.now(UTC).isoformat()


def _result_from_evidence(snapshot: EvidenceSnapshot, input_url: str) -> ResolveResult:
    return ResolveResult(
        ok=True,
        input_url=input_url,
        provider=snapshot.provider,
        article=snapshot.article,
        attempts=[
            Attempt(
                provider="evidence-archive",
                status="cache_hit",
                url=snapshot.input_url,
                final_url=snapshot.canonical_url,
            )
        ],
        cached=True,
    )


def resolve_url(
    url: str,
    *,
    timeout: float = 30.0,
    min_words: int = 150,
    cookie_file: str | Path | None = None,
    no_cache: bool = False,
    no_evidence_archive: bool = False,
    third_party: bool = True,
    provider_names: list[str] | None = None,
) -> ResolveResult:
    if timeout <= 0:
        raise ConfigurationError("timeout must be greater than zero")
    if min_words < 1:
        raise ConfigurationError("min_words must be at least one")
    normalized = validate_public_url(url)
    configured_cookie = cookie_file or os.environ.get("ARTICLEX_COOKIE_FILE")
    cookie_path = Path(configured_cookie).expanduser() if configured_cookie else None
    if cookie_path is not None and not cookie_path.is_file():
        raise RetrievalError(f"cookie file does not exist: {cookie_path}")

    hostname = (urlsplit(normalized).hostname or "").lower()
    browser_profile = articlex_home() / "browser-profiles" / "ft"
    browser_available = browser_profile.is_dir() and (
        hostname == "ft.com" or hostname.endswith(".ft.com")
    )
    requested_providers = set(provider_names or ())
    direct_selected = not requested_providers or "direct" in requested_providers
    browser_selected = not requested_providers or "authenticated-browser" in requested_providers
    access_modes = tuple(
        mode
        for mode, enabled in (
            ("cookie", cookie_path is not None and direct_selected),
            ("browser", browser_available and browser_selected),
        )
        if enabled
    )
    available_provider_names = {"direct"}
    if browser_available:
        available_provider_names.add("authenticated-browser")
    if third_party:
        available_provider_names.update(
            {"jina-reader", "removepaywalls-proxy", "wayback", "archive-today"}
        )
    missing_providers = requested_providers - available_provider_names
    if missing_providers:
        return ResolveResult(
            ok=False,
            input_url=normalized,
            error_code="UNKNOWN_PROVIDER",
            error_message=(
                f"Unknown or unavailable providers: {', '.join(sorted(missing_providers))}"
            ),
        )

    evidence_policy = EvidencePolicy(
        min_words=min_words,
        third_party=third_party,
        providers=frozenset(requested_providers),
    )
    retention_eligibility = RetentionEligibility(
        eligible=not access_modes,
        access_class="direct_public",
        reason="direct unauthenticated public provider result",
    )
    evidence_archive: EvidenceArchive | None = None
    evidence_allowed = not no_evidence_archive and retention_eligibility.eligible
    if evidence_allowed:
        try:
            evidence_archive = EvidenceArchive(articlex_home() / "evidence", now=_now_utc)
            snapshot = evidence_archive.load(normalized, evidence_policy)
        except (OSError, RetrievalError, ValueError):
            evidence_archive = None
        else:
            if snapshot:
                return _result_from_evidence(snapshot, normalized)

    cache = ResultCache()
    cache_policy = CachePolicy(
        min_words=min_words,
        third_party=third_party,
        providers=tuple(sorted(provider_names or ())),
        access_modes=access_modes,
    )
    cache_allowed = not no_cache and not access_modes
    if cache_allowed:
        cached = cache.load(normalized, cache_policy)
        if cached:
            return cached

    publisher_fetcher = HttpFetcher(
        timeout=timeout,
        cookie_file=cookie_path,
    )
    public_fetcher = HttpFetcher(timeout=timeout)
    providers: list[Provider] = [DirectProvider(publisher_fetcher, min_words=min_words)]

    if browser_available:
        providers.append(
            BrowserProfileProvider(
                browser_profile,
                allowed_domains=("ft.com",),
                min_words=min_words,
                timeout=timeout,
            )
        )

    if third_party:
        providers.extend(
            [
                JinaProvider(public_fetcher, min_words=min_words),
                RemovePaywallsProvider(public_fetcher, min_words=min_words),
                WaybackProvider(public_fetcher, min_words=min_words),
                ArchiveTodayProvider(public_fetcher, min_words=min_words),
            ]
        )

    if provider_names:
        providers = [provider for provider in providers if provider.name in requested_providers]

    try:
        result = Resolver(providers=providers).resolve(normalized)
    finally:
        publisher_fetcher.close()
        public_fetcher.close()
    if result.ok and evidence_archive is not None:
        with suppress(OSError, RetrievalError, ValueError):
            evidence_archive.store(result, eligibility=retention_eligibility)
    if result.ok and cache_allowed:
        cache.store(result, cache_policy)
    return result
