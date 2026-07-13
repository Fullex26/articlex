"""Provider adapters for publisher, reader, and public archive representations."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlsplit

from articlex.errors import RetrievalError
from articlex.extract import extract_html, extract_jina_markdown
from articlex.fetch import HttpFetcher
from articlex.models import Attempt, ProviderResult
from articlex.urls import validate_public_url


class Provider(Protocol):
    name: str

    def retrieve(self, url: str) -> ProviderResult: ...


def _result_from_html(
    *,
    provider: str,
    original_url: str,
    requested_url: str,
    fetcher: HttpFetcher,
    min_words: int,
    send_cookie_header: bool = False,
) -> ProviderResult:
    response = fetcher.get(
        requested_url,
        send_cookie_header=send_cookie_header,
    )
    article = extract_html(response.text, source_url=original_url, min_words=min_words)
    status: str = "success" if article.completeness == "full" else article.completeness
    error = None
    if response.status_code >= 400:
        status = "http_error"
        error = f"HTTP {response.status_code}"
    elif article.completeness != "full":
        error = ", ".join(article.warnings) or "incomplete article"
    return ProviderResult(
        provider=provider,
        requested_url=requested_url,
        article=article,
        attempt=Attempt(
            provider=provider,
            status=status,
            url=requested_url,
            final_url=response.final_url,
            http_status=response.status_code,
            duration_ms=response.duration_ms,
            error=error,
            word_count=article.word_count,
            completeness=article.completeness,
        ),
    )


class DirectProvider:
    name = "direct"

    def __init__(self, fetcher: HttpFetcher, *, min_words: int = 150) -> None:
        self.fetcher = fetcher
        self.min_words = min_words

    def retrieve(self, url: str) -> ProviderResult:
        return _result_from_html(
            provider=self.name,
            original_url=url,
            requested_url=url,
            fetcher=self.fetcher,
            min_words=self.min_words,
            send_cookie_header=True,
        )


class JinaProvider:
    name = "jina-reader"

    def __init__(self, fetcher: HttpFetcher, *, min_words: int = 150) -> None:
        self.fetcher = fetcher
        self.min_words = min_words

    def retrieve(self, url: str) -> ProviderResult:
        reader_url = f"https://r.jina.ai/{url}"
        response = self.fetcher.get(
            reader_url,
            headers={"Accept": "text/plain", "X-Return-Format": "markdown"},
        )
        article = extract_jina_markdown(response.text, source_url=url, min_words=self.min_words)
        status: str = "success" if article.completeness == "full" else article.completeness
        error = None if status == "success" else ", ".join(article.warnings)
        if response.status_code >= 400:
            status = "http_error"
            error = f"HTTP {response.status_code}"
        return ProviderResult(
            provider=self.name,
            requested_url=reader_url,
            article=article,
            attempt=Attempt(
                provider=self.name,
                status=status,
                url=reader_url,
                final_url=response.final_url,
                http_status=response.status_code,
                duration_ms=response.duration_ms,
                error=error,
                word_count=article.word_count,
                completeness=article.completeness,
            ),
        )


class RemovePaywallsProvider:
    """Use the same current proxy route selected by RemovePaywalls."""

    name = "removepaywalls-proxy"

    def __init__(self, fetcher: HttpFetcher, *, min_words: int = 150) -> None:
        self.fetcher = fetcher
        self.min_words = min_words

    def retrieve(self, url: str) -> ProviderResult:
        hostname = (urlsplit(url).hostname or "").lower()
        if hostname == "ft.com" or hostname.endswith(".ft.com"):
            proxy_url = f"https://ft.accessarticlenow.com/api/c/ft/proxy?q={quote(url, safe=':/')}"
        else:
            proxy_url = f"https://periscope.corsfix.com/?{url}"
        return _result_from_html(
            provider=self.name,
            original_url=url,
            requested_url=proxy_url,
            fetcher=self.fetcher,
            min_words=self.min_words,
        )


class WaybackProvider:
    name = "wayback"

    def __init__(self, fetcher: HttpFetcher, *, min_words: int = 150) -> None:
        self.fetcher = fetcher
        self.min_words = min_words

    def retrieve(self, url: str) -> ProviderResult:
        lookup_url = "https://archive.org/wayback/available?url=" + quote(url, safe="")
        lookup = self.fetcher.get(lookup_url)
        if lookup.status_code >= 400:
            raise RetrievalError(f"Wayback availability lookup returned HTTP {lookup.status_code}")
        try:
            payload = json.loads(lookup.text)
            closest = payload.get("archived_snapshots", {}).get("closest", {})
            snapshot_url = closest.get("url") if closest.get("available") else None
        except (json.JSONDecodeError, AttributeError) as exc:
            raise RetrievalError("Wayback returned invalid availability data") from exc
        if not snapshot_url:
            return ProviderResult(
                provider=self.name,
                requested_url=lookup_url,
                attempt=Attempt(
                    provider=self.name,
                    status="unavailable",
                    url=lookup_url,
                    http_status=lookup.status_code,
                    duration_ms=lookup.duration_ms,
                    error="no Wayback snapshot",
                ),
            )
        snapshot_url = str(snapshot_url).replace("http://", "https://", 1)
        return _result_from_html(
            provider=self.name,
            original_url=url,
            requested_url=snapshot_url,
            fetcher=self.fetcher,
            min_words=self.min_words,
        )


class ArchiveTodayProvider:
    name = "archive-today"

    def __init__(self, fetcher: HttpFetcher, *, min_words: int = 150) -> None:
        self.fetcher = fetcher
        self.min_words = min_words

    def retrieve(self, url: str) -> ProviderResult:
        timemap_url = f"https://archive.today/timemap/{url}"
        timemap = self.fetcher.get(timemap_url)
        if timemap.status_code >= 400:
            raise RetrievalError(f"Archive.today timemap returned HTTP {timemap.status_code}")
        snapshots = re.findall(
            r"<([^>]+)>;\s*rel=\"[^\"]*memento[^\"]*\"",
            timemap.text,
        )
        if not snapshots:
            return ProviderResult(
                provider=self.name,
                requested_url=timemap_url,
                attempt=Attempt(
                    provider=self.name,
                    status="unavailable",
                    url=timemap_url,
                    http_status=timemap.status_code,
                    duration_ms=timemap.duration_ms,
                    error="no Archive.today snapshot",
                ),
            )
        snapshot_url = snapshots[-1].replace("http://", "https://", 1)
        return _result_from_html(
            provider=self.name,
            original_url=url,
            requested_url=snapshot_url,
            fetcher=self.fetcher,
            min_words=self.min_words,
        )


class BrowserProfileProvider:
    name = "authenticated-browser"

    def __init__(
        self,
        profile_dir: Path,
        *,
        min_words: int = 150,
        timeout: float = 30.0,
    ) -> None:
        self.profile_dir = profile_dir
        self.min_words = min_words
        self.timeout = timeout

    def retrieve(self, url: str) -> ProviderResult:
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RetrievalError(
                "browser support is not installed; install articlex[browser]"
            ) from exc

        try:
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(self.profile_dir),
                    channel="chrome",
                    headless=True,
                )
                page = context.pages[0] if context.pages else context.new_page()
                response = page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=int(self.timeout * 1000),
                )
                page.wait_for_timeout(1500)
                final_url = validate_public_url(page.url)
                raw_html = page.content()
                status_code = response.status if response else None
                context.close()
        except PlaywrightTimeoutError as exc:
            raise RetrievalError("authenticated browser timed out") from exc

        article = extract_html(raw_html, source_url=url, min_words=self.min_words)
        status: str = "success" if article.completeness == "full" else article.completeness
        error = None if status == "success" else ", ".join(article.warnings)
        return ProviderResult(
            provider=self.name,
            requested_url=url,
            article=article,
            attempt=Attempt(
                provider=self.name,
                status=status,
                url=url,
                final_url=final_url,
                http_status=status_code,
                error=error,
                word_count=article.word_count,
                completeness=article.completeness,
            ),
        )
