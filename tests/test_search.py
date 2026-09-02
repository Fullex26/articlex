"""Tests for the articlex search module."""

from __future__ import annotations

import json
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
    SearchProviderError,
    SerperSearchProvider,
    index_resolved_article,
)


@pytest.fixture(autouse=True)
def _isolate_search_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)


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
# SerperSearchProvider
# ---------------------------------------------------------------------------


class TestSerperSearchProvider:
    def test_no_api_key_is_an_explicit_provider_error(self) -> None:
        provider = SerperSearchProvider(api_key="")
        with pytest.raises(SearchProviderError, match="SERPER_API_KEY"):
            provider.search("test")


# ---------------------------------------------------------------------------
# BraveSearchProvider
# ---------------------------------------------------------------------------


class TestBraveSearchProvider:
    def test_no_api_key_is_an_explicit_provider_error(self) -> None:
        provider = BraveSearchProvider(api_key="")
        with pytest.raises(SearchProviderError, match="BRAVE_SEARCH_API_KEY"):
            provider.search("test")

    def test_http_error_is_an_explicit_provider_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
        with pytest.raises(SearchProviderError, match="connection refused"):
            provider.search("test")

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

    def test_query_is_treated_as_plain_text_not_fts_syntax(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/safe",
            title="Great work",
            body="A guide to doing great work.",
            provider="direct",
        )

        results = idx.search('great "')

        assert len(results) == 1
        assert results[0].url == "https://example.com/safe"

    def test_fts_operator_words_are_searchable_as_literal_text(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/operators",
            title="Near and far",
            body="The literal words AND OR NOT NEAR are searchable.",
            provider="direct",
        )

        assert idx.search("OR")[0].url == "https://example.com/operators"
        assert idx.search("AND OR")[0].url == "https://example.com/operators"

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

    def test_indexing_same_url_replaces_existing_article(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        url = "https://example.com/article"
        idx.index_article(url=url, title="Old", body="old body", provider="direct")
        idx.index_article(url=url, title="New", body="new body", provider="direct")

        assert idx.count() == 1
        results = idx.search("new")
        assert len(results) == 1
        assert results[0].title == "New"
        assert idx.search("old") == []

    def test_schema_migration_removes_preexisting_duplicate_urls(self, tmp_path: Path) -> None:
        idx = LocalSearchIndex(data_home=tmp_path)
        conn = idx._connect()
        assert conn is not None
        url = "https://example.com/duplicate"
        conn.execute(
            "INSERT INTO articles (url, title, body, provider) VALUES (?, ?, ?, ?)",
            (url, "Old", "old body", "direct"),
        )
        conn.execute(
            "INSERT INTO articles (url, title, body, provider) VALUES (?, ?, ?, ?)",
            (url, "New", "new body", "direct"),
        )
        conn.execute("UPDATE search_meta SET value = '1' WHERE key = 'schema_version'")
        conn.commit()
        idx.close()

        migrated = LocalSearchIndex(data_home=tmp_path)

        assert migrated.count() == 1
        assert migrated.search("new")[0].title == "New"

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

    def test_local_index_does_not_change_existing_home_permissions(self, tmp_path: Path) -> None:
        data_home = tmp_path / "articlex"
        data_home.mkdir(mode=0o755)
        # A restrictive process umask can turn mkdir(mode=0o755) into 0o700.
        # Establish the intended precondition explicitly before testing that
        # LocalSearchIndex leaves an existing home directory unchanged.
        data_home.chmod(0o755)
        idx = LocalSearchIndex(data_home=data_home)
        idx.index_article(
            url="https://example.com/private",
            title="Private",
            body="private article text",
            provider="direct",
        )

        search_dir = data_home / "search"
        db_path = search_dir / "search.db"
        assert data_home.stat().st_mode & 0o777 == 0o755
        assert search_dir.stat().st_mode & 0o777 == 0o700
        assert db_path.stat().st_mode & 0o777 == 0o600

    def test_new_local_index_home_is_private(self, tmp_path: Path) -> None:
        data_home = tmp_path / "new-home"

        LocalSearchIndex(data_home=data_home)

        assert data_home.stat().st_mode & 0o777 == 0o700

    def test_corrupt_local_database_is_a_provider_failure(self, tmp_path: Path) -> None:
        data_home = tmp_path / "articlex"
        search_dir = data_home / "search"
        search_dir.mkdir(parents=True)
        (search_dir / "search.db").write_text("not a sqlite database")
        idx = LocalSearchIndex(data_home=data_home)

        with pytest.raises(SearchProviderError, match="local index"):
            idx.search("anything")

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

    def test_all_provider_failures_are_not_reported_as_empty_results(self, tmp_path: Path) -> None:
        config = SearchConfig(local_index=None, provider_order=("fail",))
        orch = SearchOrchestrator(config)
        orch._register("fail", _FailingProvider())

        with pytest.raises(SearchProviderError, match="all selected search providers failed"):
            orch.search("test", providers=["fail"])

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

    def test_provider_order_takes_precedence_over_incomparable_rank_scales(
        self, tmp_path: Path
    ) -> None:
        local = LocalSearchIndex(data_home=tmp_path)
        local.index_article(
            url="https://local.com",
            title="Local",
            body="shared topic",
            provider="direct",
        )
        web = _StubProvider(
            [
                SearchResult(
                    url="https://web.com",
                    title="Web",
                    snippet="shared topic",
                    source="web",
                    rank=1.0,
                )
            ]
        )
        orch = SearchOrchestrator(SearchConfig(local_index=local, provider_order=("local", "web")))
        orch._register("web", web)

        results = orch.search("shared", providers=["local", "web"])

        assert [result.source for result in results] == ["local", "web"]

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

    def test_nonpositive_limit_is_rejected_by_python_api(self, tmp_path: Path) -> None:
        orch = SearchOrchestrator(
            SearchConfig(
                local_index=LocalSearchIndex(data_home=tmp_path), provider_order=("local",)
            )
        )

        with pytest.raises(SearchProviderError, match="limit must be at least one"):
            orch.search("test", limit=0)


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

    def test_search_json_provider_failure_is_nonzero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        from articlex.cli import main

        result = main(["search", "nonexistentzzzz", "--json", "--no-local"])
        assert result != 0

    def test_search_unknown_provider_is_nonzero(self) -> None:
        from articlex.cli import main

        assert main(["search", "test", "--providers", "nonsense", "--json"]) != 0

    def test_search_nonpositive_limit_is_nonzero(self) -> None:
        from articlex.cli import main

        assert main(["search", "test", "--limit", "0", "--json"]) != 0

    def test_search_invalid_numeric_type_is_machine_readable_json(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from articlex.cli import main

        assert main(["search", "test", "--limit", "not-an-int", "--json"]) != 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert payload["error"]["code"] == "CONFIGURATION_ERROR"

    def test_corrupt_local_database_is_machine_readable_provider_failure(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
        search_dir = tmp_path / "search"
        search_dir.mkdir()
        (search_dir / "search.db").write_text("not a sqlite database")
        from articlex.cli import main

        assert main(["search", "test", "--providers", "local", "--json"]) != 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert payload["error"]["code"] == "SEARCH_PROVIDER_ERROR"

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
        assert result != 0

    def test_search_stdin(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
        monkeypatch.setenv("SERPER_API_KEY", "")
        monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
        import io
        import sys

        from articlex.cli import main

        stdin_data = "test query from stdin"
        with monkeypatch.context() as m:
            m.setattr(sys, "stdin", io.StringIO(stdin_data))
            result = main(["search", "--json", "--providers", "local"])
            assert result == 0

    def test_search_resolve_forwards_timeout_and_privacy_controls(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
        idx = LocalSearchIndex(data_home=tmp_path)
        idx.index_article(
            url="https://example.com/article",
            title="Article",
            body="privacy controls",
            provider="direct",
        )
        captured: dict[str, Any] = {}

        def fake_resolve(url: str, **kwargs: Any) -> Any:
            from articlex.models import ResolveResult

            captured.update({"url": url, **kwargs})
            return ResolveResult(ok=False, input_url=url, error_message="not resolved")

        monkeypatch.setattr("articlex.cli.resolve_url", fake_resolve)
        from articlex.cli import main

        result = main(
            [
                "search",
                "privacy",
                "--providers",
                "local",
                "--resolve",
                "--no-third-party",
                "--timeout",
                "12",
                "--json",
            ]
        )

        assert result == 0
        assert captured["timeout"] == 12.0
        assert captured["third_party"] is False
