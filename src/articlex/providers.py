"""Provider adapters for publisher, reader, and public archive representations."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

from articlex.errors import InvalidURLError, RetrievalError
from articlex.extract import extract_html, extract_jina_markdown
from articlex.fetch import HttpFetcher
from articlex.models import Attempt, ProviderResult
from articlex.urls import resolve_public_addresses, validate_public_url


class Provider(Protocol):
    name: str

    def retrieve(self, url: str) -> ProviderResult: ...


def _media_type(value: str) -> str:
    return value.partition(";")[0].strip().lower()


def _is_access_destination(value: str) -> bool:
    path = urlsplit(value).path.lower().rstrip("/")
    return any(
        path == marker or path.startswith(f"{marker}/")
        for marker in ("/login", "/signin", "/subscribe", "/account")
    )


def _result_from_html(
    *,
    provider: str,
    original_url: str,
    requested_url: str,
    fetcher: HttpFetcher,
    min_words: int,
) -> ProviderResult:
    response = fetcher.get(requested_url)
    if response.status_code != 200:
        response_status = "partial_response" if response.status_code == 206 else "http_error"
        return ProviderResult(
            provider=provider,
            requested_url=requested_url,
            attempt=Attempt(
                provider=provider,
                status=response_status,
                url=requested_url,
                final_url=response.final_url,
                http_status=response.status_code,
                duration_ms=response.duration_ms,
                error=f"HTTP {response.status_code}",
            ),
        )
    if _is_access_destination(response.final_url):
        return ProviderResult(
            provider=provider,
            requested_url=requested_url,
            attempt=Attempt(
                provider=provider,
                status="blocked",
                url=requested_url,
                final_url=response.final_url,
                http_status=response.status_code,
                duration_ms=response.duration_ms,
                error="redirected to an access or account page",
            ),
        )
    if _media_type(response.content_type) not in {"text/html", "application/xhtml+xml"}:
        return ProviderResult(
            provider=provider,
            requested_url=requested_url,
            attempt=Attempt(
                provider=provider,
                status="unsupported_content_type",
                url=requested_url,
                final_url=response.final_url,
                http_status=response.status_code,
                duration_ms=response.duration_ms,
                error=f"unsupported content type: {response.content_type or 'missing'}",
            ),
        )
    article = extract_html(response.text, source_url=original_url, min_words=min_words)
    status: str = "success" if article.completeness == "full" else article.completeness
    error = None
    if article.completeness != "full":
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
        if response.status_code != 200:
            response_status = "partial_response" if response.status_code == 206 else "http_error"
            return ProviderResult(
                provider=self.name,
                requested_url=reader_url,
                attempt=Attempt(
                    provider=self.name,
                    status=response_status,
                    url=reader_url,
                    final_url=response.final_url,
                    http_status=response.status_code,
                    duration_ms=response.duration_ms,
                    error=f"HTTP {response.status_code}",
                ),
            )
        if _media_type(response.content_type) not in {
            "text/plain",
            "text/markdown",
        }:
            return ProviderResult(
                provider=self.name,
                requested_url=reader_url,
                attempt=Attempt(
                    provider=self.name,
                    status="unsupported_content_type",
                    url=reader_url,
                    final_url=response.final_url,
                    http_status=response.status_code,
                    duration_ms=response.duration_ms,
                    error=f"unsupported content type: {response.content_type or 'missing'}",
                ),
            )
        article = extract_jina_markdown(response.text, source_url=url, min_words=self.min_words)
        status: str = "success" if article.completeness == "full" else article.completeness
        error = None if status == "success" else ", ".join(article.warnings)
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


def _browser_request_allowed(url: str, input_hostname: str) -> bool:
    target = urlsplit(url)
    if target.scheme not in {"http", "https"}:
        return True
    if (target.hostname or "").lower().rstrip(".") != input_hostname.lower().rstrip("."):
        return False
    try:
        validate_public_url(url)
    except InvalidURLError:
        return False
    return target.scheme == "https"


def _browser_host_resolver_rule(hostname: str) -> str:
    addresses = resolve_public_addresses(hostname, 443)
    address = next((value for value in addresses if ":" not in value), addresses[0])
    return f"--host-resolver-rules=MAP {hostname} {address}, EXCLUDE localhost"


def _capture_browser_html(
    context: Any,
    validated_url: str,
    input_hostname: str,
    *,
    timeout: float,
) -> tuple[str, str, int | None, str]:
    try:
        page = context.pages[0] if context.pages else context.new_page()

        def guard_request(route: Any) -> None:
            if not _browser_request_allowed(route.request.url, input_hostname):
                route.abort("blockedbyclient")
                return
            route.continue_()

        context.route("**/*", guard_request)
        response = page.goto(
            validated_url,
            wait_until="domcontentloaded",
            timeout=int(timeout * 1000),
        )
        page.wait_for_timeout(1500)
        final_url = validate_public_url(page.url)
        if (urlsplit(final_url).hostname or "").lower().rstrip(".") != input_hostname:
            raise RetrievalError("authenticated browser left the pinned publisher host")
        raw_html = page.content()
        status_code = response.status if response else None
        content_type = response.headers.get("content-type", "") if response else ""
        return final_url, raw_html, status_code, content_type
    finally:
        context.close()


class BrowserProfileProvider:
    name = "authenticated-browser"

    def __init__(
        self,
        profile_dir: Path,
        *,
        allowed_domains: tuple[str, ...],
        min_words: int = 150,
        timeout: float = 30.0,
    ) -> None:
        self.profile_dir = profile_dir
        self.allowed_domains = tuple(domain.lower().lstrip(".") for domain in allowed_domains)
        self.min_words = min_words
        self.timeout = timeout

    def retrieve(self, url: str) -> ProviderResult:
        def allowed_hostname(hostname: str) -> bool:
            lowered = hostname.lower().rstrip(".")
            return any(
                lowered == domain or lowered.endswith(f".{domain}")
                for domain in self.allowed_domains
            )

        validated_url = validate_public_url(url)
        parsed_input = urlsplit(validated_url)
        if parsed_input.scheme != "https":
            raise RetrievalError("authenticated browser requires HTTPS")
        input_hostname = parsed_input.hostname or ""
        if not allowed_hostname(input_hostname):
            raise RetrievalError("authenticated browser is not allowed for this publisher")
        try:
            from playwright.sync_api import Error as PlaywrightError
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
                    args=[_browser_host_resolver_rule(input_hostname)],
                )
                final_url, raw_html, status_code, content_type = _capture_browser_html(
                    context,
                    validated_url,
                    input_hostname,
                    timeout=self.timeout,
                )
        except PlaywrightError as exc:
            raise RetrievalError("authenticated browser navigation failed") from exc

        if status_code is None or status_code != 200:
            response_status = "partial_response" if status_code == 206 else "http_error"
            return ProviderResult(
                provider=self.name,
                requested_url=url,
                attempt=Attempt(
                    provider=self.name,
                    status=response_status,
                    url=url,
                    final_url=final_url,
                    http_status=status_code,
                    error=f"HTTP {status_code if status_code is not None else 'unknown'}",
                ),
            )
        if _media_type(content_type) not in {"text/html", "application/xhtml+xml"}:
            return ProviderResult(
                provider=self.name,
                requested_url=url,
                attempt=Attempt(
                    provider=self.name,
                    status="unsupported_content_type",
                    url=url,
                    final_url=final_url,
                    http_status=status_code,
                    error=f"unsupported content type: {content_type or 'missing'}",
                ),
            )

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
