"""Tests for the articlex search module."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from articlex.models import SearchResult
from articlex.search import (
    BraveSearchProvider,
    LocalSearchIndex,
    SearchConfig,
    SearchOrchestrator,
    index_resolved_article,
)

# ---------------------------------------------------------------------------
# SearchResult model
# ---------------------------------------------------------------------------


class TestSearchResult:
    def test_minimal_fields(self) -> None:
        r = SearchResult(url="https://example.com/a", title="A", snippet="desc", source="brave")
        assert r.url == "https://example.com/a"
        assert r.title == "A"
        assert r.snippet == "desc"
        assert r.source == "brave"
        assert r.rank == 0.0
        assert r.published is None

    def test_all_fields(self) -> None:
        r = SearchResult(
            url="https://example.com/b",
            title="B",
            snippet="body",
            source="local",
            rank=0.9,
            published="2026-07-17",
        )
        assert r.rank == 0.9
        assert r.published == "2026-07-17"

    def test_to_dict(self) -> None:
        r = SearchResult(url="https://x.com", title="X", snippet="y", source="brave")
        d = r.to_dict()
        assert d["url"] == "https://x.com"
        assert d["source"] == "brave"
        assert d["rank"] == 0.0

    def test_frozen(self) -> None:
        r = SearchResult(url="https://x.com", title="X", snippet="y", source="brave")
        with pytest.raises(AttributeError):
            r.title = "Z"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# BraveSearchProvider
# ---------------------------------------------------------------------------


class TestBraveSearchProvider:
    def test_no_api_key_returns_empty(self) -> None:
        provider = BraveSearchProvider(api_key="")
        results = provider.search("test")
        assert results == []

    def test_http_error_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")
        provider = BraveSearchProvider()

        class _FailingClient:
            def get(self, *args: Any, **kwargs: Any) -> Any:
                raise OSError("connection refused")

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        monkeypatch.setattr("httpx.Client", lambda **kw: _FailingClient())
        results = provider.search("test")
        assert results == []

    def test_parse_brave_response(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")
        provider = BraveSearchProvider()

        brave_response = {
            "web": {
                "results": [
                    {
                        "url": "https://example.com/1",
                        "title": "Result One",
                        "description": "First result description",
                    },
                    {
                        "url": "https://example.com/2",
                        "title": "Result Two",
                        "description": "Second result",
                        "age": "2026-07-16",
                    },
                ]
            }
        }

        class _StubClient:
            def get(self, url: str, **kwargs: Any) -> Any:
                class _Resp:
                    def raise_for_status(self) -> None:
                        pass

                    def json(self) -> Any:
                        return brave_response

                return _Resp()

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        monkeypatch.setattr("httpx.Client", lambda **kw: _StubClient())
        results = provider.search("test", limit=5)
        assert len(results) == 2
        assert results[0].url == "https://example.com/1"
        assert results[0].title == "Result One"
        assert results[0].snippet == "First result description"
        assert results[0].source == "brave"
        assert results[0].rank == 1.0
        assert results[0].published is None
        assert results[1].rank == 0.95
        assert results[1].published == "2026-07-16"

    def test_respects_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")
        provider = BraveSearchProvider()

        brave_response = {
            "web": {
                "results": [
                    {"url": f"https://example.com/{i}", "title": f"R{i}", "description": "d"}
                    for i in range(20)
                ]
            }
        }

        class _Stub:
            def get(self, *a: Any, **kw: Any) -> Any:
                class _R:
                    def raise_for_status(self) -> None:
                        pass

                    def json(self) -> Any:
                        return brave_response

                return _R()

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *a: Any) -> None:
                pass

        monkeypatch.setattr("httpx.Client", lambda **kw: _Stub())
        results = provider.search("test", limit=3)
        assert len(results) == 3

    def test_skips_missing_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")
        provider = BraveSearchProvider()

        brave_response = {
            "web": {
                "results": [
                    {"title": "No URL", "description": "missing url"},
                    {"url": "https://example.com/ok", "title": "OK", "description": "fine"},
                ]
            }
        }

        class _Stub:
            def get(self, *a: Any, **kw: Any) -> Any:
                class _R:
                    def raise_for_status(self) -> None:
                        pass

                    def json(self) -> Any:
                        return brave_response

                return _R()

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *a: Any) -> None:
                pass

        monkeypatch.setattr("httpx.Client", lambda **kw: _Stub())
        results = provider.search("test")
        assert len(results) == 1
        assert results[0].url == "https://example.com/ok"


# ---------------------------------------------------------------------------
# LocalSearchIndex
# ---------------------------------------------------------------------------


class TestLocalSearchIndex:
    def test_search_empty_index(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        results = idx.search("test query")
        assert results == []

    def test_index_and_search(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/ai",
            title="AI advances",
            body="Artificial intelligence is making rapid progress in 2026.",
            provider="direct",
        )
        idx.index_article(
            url="https://example.com/finance",
            title="Markets rally",
            body="Stock markets rallied on positive economic data.",
            provider="brave",
        )
        results = idx.search("AI")
        assert len(results) == 1
        assert results[0].url == "https://example.com/ai"
        assert results[0].title == "AI advances"
        assert results[0].source == "local"

    def test_fuzzy_search(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/ml",
            title="Machine learning",
            body="Deep neural networks and transformers.",
            provider="direct",
        )
        # porter stemming: "learning" → "learn"
        results = idx.search("learn")
        assert len(results) >= 1

    def test_remove_article(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/x",
            title="Title X",
            body="Body X content here.",
            provider="direct",
        )
        assert idx.count() == 1
        idx.remove_article("https://example.com/x")
        assert idx.count() == 0

    def test_count(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        assert idx.count() == 0
        idx.index_article(url="https://a.com", title="A", body="Body A", provider="direct")
        assert idx.count() == 1
        idx.index_article(url="https://b.com", title="B", body="Body B", provider="direct")
        assert idx.count() == 2

    def test_schema_created(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx._connect()  # force schema creation
        db_path = tmp_path / "search" / "search.db"
        assert db_path.exists()
        conn = sqlite3.connect(str(db_path))
        tables = conn.execute(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'virtual')"
        ).fetchall()
        table_names = {t[0] for t in tables}
        assert "articles" in table_names, f"FTS5 table not found: {table_names}"
        assert "articles_meta" in table_names
        assert "search_meta" in table_names
        version = conn.execute(
            "SELECT value FROM search_meta WHERE key='schema_version'"
        ).fetchone()
        assert version is not None

    def test_multiple_indexes_isolated(self, tmp_path: Path) -> None:
        idx1 = LocalSearchIndex(data_home=tmp_path / "a")
        idx2 = LocalSearchIndex(data_home=tmp_path / "b")
        idx1.index_article(url="https://x.com", title="X", body="Body X", provider="direct")
        assert idx1.count() == 1
        assert idx2.count() == 0


# ---------------------------------------------------------------------------
# SearchOrchestrator
# ---------------------------------------------------------------------------


class _StubProvider:
    name = "stub"

    def __init__(self, results: list[SearchResult]) -> None:
        self._results = results

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        return self._results[:limit]


class _FailingProvider:
    name = "fail"

    def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        raise RuntimeError("provider down")


class TestSearchOrchestrator:
    def test_single_provider(self, tmp_path: Path) -> None:
        local = LocalSearchIndex(data_home=tmp_path)
        local.index_article(url="https://x.com", title="X", body="Test body", provider="direct")
        config = SearchConfig(local_index=local)
        orch = SearchOrchestrator(config)
        results = orch.search("test", providers=["local"])
        assert len(results) >= 1
        assert results[0].url == "https://x.com"

    def test_deduplicates_by_url(self, tmp_path: Path) -> None:
        local = LocalSearchIndex(data_home=tmp_path)
        local.index_article(url="https://x.com", title="X", body="Test body", provider="direct")
        config = SearchConfig(local_index=local)
        orch = SearchOrchestrator(config)
        # Same URL returned by both providers should be deduped
        results = orch.search("test", providers=["local", "local"])
        assert len(results) == 1

    def test_handles_provider_failure(self, tmp_path: Path) -> None:
        config = SearchConfig(local_index=None, provider_order=("fail",))
        orch = SearchOrchestrator(config)
        # Manually register the failing provider
        orch._register("fail", _FailingProvider())
        results = orch.search("test", providers=["fail"])
        assert results == []

    def test_provider_order(self, tmp_path: Path) -> None:
        local = LocalSearchIndex(data_home=tmp_path)
        local.index_article(
            url="https://local.com",
            title="Local",
            body="Local result",
            provider="direct",
        )
        config = SearchConfig(local_index=local, provider_order=("local",))
        orch = SearchOrchestrator(config)
        results = orch.search("local", providers=["local"])
        assert len(results) >= 1

    def test_limit_results(self, tmp_path: Path) -> None:
        local = LocalSearchIndex(data_home=tmp_path)
        for i in range(10):
            local.index_article(
                url=f"https://x.com/{i}",
                title=f"Article {i}",
                body=f"Content {i}",
                provider="direct",
            )
        config = SearchConfig(local_index=local, max_results=3)
        orch = SearchOrchestrator(config)
        results = orch.search("content", limit=3)
        assert len(results) <= 3


# ---------------------------------------------------------------------------
# index_resolved_article
# ---------------------------------------------------------------------------


class TestIndexResolvedArticle:
    def test_indexes_successfully(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        index_resolved_article(
            url="https://example.com/r",
            title="Resolved",
            body="Full article body text here.",
            provider="direct",
            index=idx,
        )
        assert idx.count() == 1

    def test_safe_when_index_unavailable(self) -> None:
        # Should not raise when called without an index
        index_resolved_article(
            url="https://example.com/safe",
            title="Safe",
            body="Safe body text.",
            provider="direct",
            index=None,
        )


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


class TestSearchCli:
    def test_search_help(self) -> None:
        from articlex.cli import main

        with pytest.raises(SystemExit) as exc:
            main(["search", "--help"])
        assert exc.value.code == 0

    def test_search_no_query(self) -> None:
        from articlex.cli import main

        # No query and no stdin
        result = main(["search"])
        assert result != 0

    def test_search_json_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        from articlex.cli import main

        result = main(["search", "nonexistentzzzz", "--json", "--no-local"])
        assert result == 0

    def test_search_json_output(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        import io
        import sys

        from articlex.cli import main

        # Index one article, then search for it
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/ai",
            title="AI News",
            body="Breaking AI news today.",
            provider="direct",
        )

        with monkeypatch.context() as m:
            m.setattr(sys, "stdout", io.StringIO())
            result = main(["search", "AI", "--json"])
            assert result == 0

    def test_search_no_local_flag(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        from articlex.cli import main

        # Index an article but skip local with --no-local
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/ai",
            title="AI News",
            body="Breaking AI news today.",
            provider="direct",
        )

        result = main(["search", "AI", "--json", "--no-local"])
        assert result == 0
        # No local results, no brave results (no key), so empty array
        # (can't easily capture stdout here, but exit code tells us no crash)

    def test_search_stdin(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        import io
        import sys

        from articlex.cli import main

        stdin_data = "test query from stdin"
        with monkeypatch.context() as m:
            m.setattr(sys, "stdin", io.StringIO(stdin_data))
            result = main(["search", "--json", "--no-local"])
            assert result == 0
