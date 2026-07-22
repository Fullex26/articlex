"""Search providers and orchestrator for article discovery."""

from __future__ import annotations

import json
import os
import re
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


class SearchProviderError(RuntimeError):
    """A selected search provider could not execute the request."""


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
        self._api_key = api_key if api_key is not None else os.environ.get("SERPER_API_KEY", "")

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if not self._api_key:
            raise SearchProviderError("serper requires SERPER_API_KEY")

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
            raise SearchProviderError(f"serper: {exc}") from exc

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
        self._api_key = (
            api_key if api_key is not None else os.environ.get("BRAVE_SEARCH_API_KEY", "")
        )

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if not self._api_key:
            raise SearchProviderError("brave requires BRAVE_SEARCH_API_KEY")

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
            raise SearchProviderError(f"brave: {exc}") from exc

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
_SCHEMA_VERSION = 2


def _plain_text_fts_query(query: str) -> str | None:
    """Convert user input into a safe FTS5 query with no operator semantics."""
    tokens = re.findall(r"[^\W_]+", query)
    if not tokens:
        return None
    return " AND ".join(f'"{token}"' for token in tokens)


class LocalSearchIndex:
    """Full-text search over locally resolved articles using SQLite FTS5.

    The index lives at ``$ARTICLEX_HOME/search/search.db``.
    """

    name = "local"

    def __init__(self, data_home: Path | None = None) -> None:
        self._data_home = data_home or articlex_home()
        self._db_path = self._data_home / _SEARCH_DB
        home_existed = self._data_home.exists()
        self._data_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not home_existed:
            self._data_home.chmod(0o700)
        if self._db_path.parent.is_symlink():
            raise SearchProviderError("local index directory must not be a symbolic link")
        self._db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._db_path.parent.chmod(0o700)
        self._conn: sqlite3.Connection | None = None

    # -- public API -------------------------------------------------------

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        """Search the local index for *query*."""
        conn = self._connect()
        if conn is None:
            return []
        fts_query = _plain_text_fts_query(query)
        if fts_query is None:
            return []
        cursor = conn.execute(
            "SELECT url, title, body, provider, rank "
            "FROM articles WHERE articles MATCH ? "
            "ORDER BY rank LIMIT ?",
            (fts_query, limit),
        )
        results: list[SearchResult] = []
        for position, (url, title, body, _provider, _rank) in enumerate(cursor):
            results.append(
                SearchResult(
                    url=url,
                    title=title,
                    snippet=body[:300] if body else "",
                    source="local",
                    rank=max(0.0, 1.0 - (position * 0.05)),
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
        conn.execute("DELETE FROM articles WHERE url = ?", (url,))
        conn.execute(
            "INSERT INTO articles (url, title, body, provider) VALUES (?, ?, ?, ?)",
            (url, title, body, provider),
        )
        conn.commit()
        self._secure_database_files()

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
            self._secure_database_files()
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=OFF")
            conn.row_factory = sqlite3.Row
            self._ensure_schema(conn)
            self._conn = conn
            return conn
        except sqlite3.Error as exc:
            raise SearchProviderError(f"local index: {exc}") from exc

    def _secure_database_files(self) -> None:
        for path in (
            self._db_path,
            self._db_path.with_name(f"{self._db_path.name}-wal"),
            self._db_path.with_name(f"{self._db_path.name}-shm"),
        ):
            if path.exists():
                path.chmod(0o600)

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
        if version is not None and int(version[0]) < 2:
            conn.execute(
                "DELETE FROM articles WHERE rowid NOT IN "
                "(SELECT MAX(rowid) FROM articles GROUP BY url)"
            )
            conn.execute(
                "UPDATE search_meta SET value = ? WHERE key = 'schema_version'",
                (str(_SCHEMA_VERSION),),
            )
        conn.commit()
        self._secure_database_files()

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

    serper_api_key: str | None = None
    brave_api_key: str | None = None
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

        Provider order is authoritative across backends because native score scales are
        not comparable. Within each provider, native rank is preserved. The first
        occurrence of a duplicate URL wins.
        """
        limit = self._config.max_results if limit is None else limit
        if limit < 1:
            raise SearchProviderError("limit must be at least one")
        requested = providers or list(self._config.provider_order)
        unknown = [name for name in requested if name not in self._providers]
        if unknown:
            raise SearchProviderError(f"unknown search provider(s): {', '.join(unknown)}")
        active = list(requested)
        if not active:
            raise SearchProviderError("no search providers selected")
        all_results: list[SearchResult] = []
        seen_urls: set[str] = set()
        successful_providers: list[str] = []
        failures: list[str] = []

        for name in active:
            provider = self._providers[name]
            try:
                results = provider.search(query, limit=limit)
            except Exception as exc:
                print(f"articlex search: {name}: {exc}", file=sys.stderr)
                failures.append(f"{name}: {exc}")
                continue
            successful_providers.append(name)
            for result in results:
                if result.url not in seen_urls:
                    seen_urls.add(result.url)
                    all_results.append(result)

        if not successful_providers:
            details = "; ".join(failures) or "no provider completed"
            raise SearchProviderError(f"all selected search providers failed: {details}")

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
        except (OSError, SearchProviderError):
            return
    try:
        index.index_article(url, title, body, provider)
    except (OSError, sqlite3.Error, SearchProviderError) as exc:
        print(f"articlex: local search index: {exc}", file=sys.stderr)
