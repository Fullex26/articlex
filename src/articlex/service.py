"""Application service that wires validation, providers, resolver, and cache."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from articlex.cache import CachePolicy, ResultCache, articlex_home
from articlex.errors import ConfigurationError
from articlex.fetch import HttpFetcher
from articlex.models import ResolveResult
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


def resolve_url(
    url: str,
    *,
    timeout: float = 30.0,
    min_words: int = 150,
    cookie_file: str | Path | None = None,
    no_cache: bool = False,
    third_party: bool = True,
    provider_names: list[str] | None = None,
) -> ResolveResult:
    if timeout <= 0:
        raise ConfigurationError("timeout must be greater than zero")
    if min_words < 1:
        raise ConfigurationError("min_words must be at least one")
    normalized = validate_public_url(url)
    cache = ResultCache()
    cache_policy = CachePolicy(
        min_words=min_words,
        third_party=third_party,
        providers=tuple(sorted(provider_names or ())),
    )
    if not no_cache:
        cached = cache.load(normalized, cache_policy)
        if cached:
            return cached

    publisher_fetcher = HttpFetcher(
        timeout=timeout,
        cookie_file=cookie_file or os.environ.get("ARTICLEX_COOKIE_FILE"),
    )
    public_fetcher = HttpFetcher(timeout=timeout)
    providers: list[Provider] = [DirectProvider(publisher_fetcher, min_words=min_words)]

    hostname = (urlsplit(normalized).hostname or "").lower()
    browser_profile = articlex_home() / "browser-profiles" / "ft"
    if browser_profile.is_dir() and (hostname == "ft.com" or hostname.endswith(".ft.com")):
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
        requested = set(provider_names)
        providers = [provider for provider in providers if provider.name in requested]
        missing = requested - {provider.name for provider in providers}
        if missing:
            publisher_fetcher.close()
            public_fetcher.close()
            return ResolveResult(
                ok=False,
                input_url=normalized,
                error_code="UNKNOWN_PROVIDER",
                error_message=f"Unknown or unavailable providers: {', '.join(sorted(missing))}",
            )

    try:
        result = Resolver(providers=providers).resolve(normalized)
    finally:
        publisher_fetcher.close()
        public_fetcher.close()
    if result.ok and not no_cache:
        cache.store(result, cache_policy)
    return result
