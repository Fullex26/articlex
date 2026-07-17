"""Search providers and orchestrator for article discovery."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from articlex.cache import articlex_home
from articlex.models import SearchResult

# ---------------------------------------------------------------------------
# Search provider protocol
# ---------------------------------------------------------------------------


class SearchProvider(Protocol):
    """Protocol for search backends."""

    name: str

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...


# ---------------------------------------------------------------------------
# Serper (Google SERP) API
# ---------------------------------------------------------------------------

_SERPER_ENDPOINT = "https://google.serper.dev/search"


class SerperSearchProvider:
    """Search using Serper's Google SERP API.

    Fast, cheap (~$0.30/1k queries), and the best freshness for news.
    Requires the ``SERPER_API_KEY`` environment variable.
    """

    name = "serper"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("SERPER_API_KEY", "")

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if not self._api_key:
            return []

        payload = {"q": query, "num": min(limit, 20)}
        headers = {
            "X-API-KEY": self._api_key,
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(_SERPER_ENDPOINT, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, OSError, json.JSONDecodeError) as exc:
            print(f"articlex search: serper: {exc}", file=sys.stderr)
            return []

        results: list[SearchResult] = []
        # Organic results
        for item in data.get("organic", []):
            url = (item.get("link") or "").strip()
            if not url:
                continue
            results.append(
                SearchResult(
                    url=url,
                    title=(item.get("title") or "").strip(),
                    snippet=(item.get("snippet") or "").strip(),
                    source="serper",
                    rank=1.0 - (len(results) * 0.05),
                    published=item.get("date") or None,
                )
            )
            if len(results) >= limit:
                break
        # Also include top news results (very fresh)
        news_count = 0
        for item in data.get("news", []):
            url = (item.get("link") or "").strip()
            if not url:
                continue
            if len(results) >= limit:
                break
            results.append(
                SearchResult(
                    url=url,
                    title=(item.get("title") or "").strip(),
                    snippet=(item.get("snippet") or "").strip(),
                    source="serper",
                    rank=1.0 - (len(results) * 0.05),
                    published=item.get("date") or None,
                )
            )
            news_count += 1
        return results


# ---------------------------------------------------------------------------
# Brave Search API
# ---------------------------------------------------------------------------

_BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


class BraveSearchProvider:
    """Search using the Brave Search API.

    Requires the ``BRAVE_SEARCH_API_KEY`` environment variable.
    """

    name = "brave"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("BRAVE_SEARCH_API_KEY", "")

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if not self._api_key:
            return []

        params: dict[str, str | int] = {"q": query, "count": min(limit, 20)}
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": self._api_key,
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(_BRAVE_ENDPOINT, params=params, headers=headers)
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, OSError, json.JSONDecodeError) as exc:
            print(f"articlex search: brave: {exc}", file=sys.stderr)
            return []

        results: list[SearchResult] = []
        for item in data.get("web", {}).get("results", []):
            url = (item.get("url") or "").strip()
            if not url:
                continue
            results.append(
                SearchResult(
                    url=url,
                    title=(item.get("title") or "").strip(),
                    snippet=(item.get("description") or "").strip(),
                    source="brave",
                    rank=1.0 - (len(results) * 0.05),  # positional decay
                    published=item.get("age") or None,
                )
            )
            if len(results) >= limit:
                break
        return results


# ---------------------------------------------------------------------------
# Local FTS5 search index
# ---------------------------------------------------------------------------

_SEARCH_DB = "search/search.db"
_SCHEMA_VERSION = 1


class LocalSearchIndex:
    """Full-text search over locally resolved articles using SQLite FTS5.

    The index lives at ``$ARTICLEX_HOME/search/search.db``.
    """

    name = "local"

    def __init__(self, data_home: Path | None = None) -> None:
        self._data_home = data_home or articlex_home()
        self._db_path = self._data_home / _SEARCH_DB
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    # -- public API -------------------------------------------------------

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        """Search the local index for *query*."""
        conn = self._connect()
        if conn is None:
            return []
        cursor = conn.execute(
            "SELECT url, title, body, provider, rank "
            "FROM articles WHERE articles MATCH ? "
            "ORDER BY rank LIMIT ?",
            (query, limit),
        )
        results: list[SearchResult] = []
        for url, title, body, _provider, rank in cursor:
            results.append(
                SearchResult(
                    url=url,
                    title=title,
                    snippet=body[:300] if body else "",
                    source="local",
                    rank=float(rank),
                )
            )
        return results

    def index_article(
        self,
        url: str,
        title: str,
        body: str,
        provider: str,
    ) -> None:
        """Add or update an article in the local search index."""
        conn = self._connect()
        if conn is None:
            return
        conn.execute(
            "INSERT OR REPLACE INTO articles (url, title, body, provider) VALUES (?, ?, ?, ?)",
            (url, title, body, provider),
        )
        conn.commit()

    def remove_article(self, url: str) -> None:
        """Remove an article from the local search index."""
        conn = self._connect()
        if conn is None:
            return
        conn.execute("DELETE FROM articles WHERE url = ?", (url,))
        conn.commit()

    def count(self) -> int:
        """Return the number of indexed articles."""
        conn = self._connect()
        if conn is None:
            return 0
        row = conn.execute("SELECT COUNT(*) FROM articles").fetchone()
        return row[0] if row else 0

    # -- internals --------------------------------------------------------

    def _connect(self) -> sqlite3.Connection | None:
        if self._conn is not None:
            return self._conn
        try:
            conn = sqlite3.connect(str(self._db_path))
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=OFF")
            conn.row_factory = sqlite3.Row
            self._ensure_schema(conn)
            self._conn = conn
            return conn
        except sqlite3.Error as exc:
            print(f"articlex search: local index: {exc}", file=sys.stderr)
            return None

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE TABLE IF NOT EXISTS search_meta (  key TEXT PRIMARY KEY,  value TEXT)")
        version = conn.execute(
            "SELECT value FROM search_meta WHERE key = 'schema_version'"
        ).fetchone()
        if version is None:
            conn.execute(
                "INSERT INTO search_meta VALUES ('schema_version', ?)",
                (str(_SCHEMA_VERSION),),
            )

        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS articles USING fts5("
            "  url UNINDEXED,"
            "  title,"
            "  body,"
            "  provider UNINDEXED,"
            "  tokenize='porter unicode61'"
            ")"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS articles_meta (  url TEXT PRIMARY KEY,  indexed_at TEXT)"
        )
        conn.commit()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


# ---------------------------------------------------------------------------
# Search orchestrator
# ---------------------------------------------------------------------------


@dataclass
class SearchConfig:
    """Configuration for the search orchestrator."""

    serper_api_key: str = ""
    brave_api_key: str = ""
    local_index: LocalSearchIndex | None = None
    max_results: int = 10
    provider_order: tuple[str, ...] = ("local", "serper")


class SearchOrchestrator:
    """Coordinates multiple search providers, deduplicates, and ranks results."""

    def __init__(self, config: SearchConfig) -> None:
        self._config = config
        self._providers: dict[str, SearchProvider] = {}
        self._register("serper", SerperSearchProvider(api_key=config.serper_api_key))
        self._register("brave", BraveSearchProvider(api_key=config.brave_api_key))
        if config.local_index is not None:
            self._register("local", config.local_index)

    def _register(self, name: str, provider: SearchProvider) -> None:
        self._providers[name] = provider

    def search(
        self,
        query: str,
        *,
        limit: int | None = None,
        providers: list[str] | None = None,
    ) -> list[SearchResult]:
        """Run *query* across selected providers, deduplicate, and return ranked results.

        Results are ordered: local (exact) → brave (ranked).
        Duplicate URLs are resolved by taking the highest-ranked result.
        """
        limit = limit or self._config.max_results
        active = [
            name
            for name in (providers or list(self._config.provider_order))
            if name in self._providers
        ]
        all_results: list[SearchResult] = []
        seen_urls: set[str] = set()

        for name in active:
            provider = self._providers[name]
            try:
                results = provider.search(query, limit=limit)
            except Exception as exc:
                print(f"articlex search: {name}: {exc}", file=sys.stderr)
                continue
            for result in results:
                if result.url not in seen_urls:
                    seen_urls.add(result.url)
                    all_results.append(result)

        all_results.sort(key=lambda r: r.rank, reverse=True)
        return all_results[:limit]


# ---------------------------------------------------------------------------
# Convenience: index a resolved article
# ---------------------------------------------------------------------------


def index_resolved_article(
    url: str,
    title: str,
    body: str,
    provider: str,
    index: LocalSearchIndex | None = None,
) -> None:
    """Add a resolved article to the local search index.

    Safe to call even when the index is unavailable (logs to stderr on failure).
    """
    if index is None:
        try:
            index = LocalSearchIndex()
        except OSError:
            return
    try:
        index.index_article(url, title, body, provider)
    except (OSError, sqlite3.Error) as exc:
        print(f"articlex: local search index: {exc}", file=sys.stderr)
