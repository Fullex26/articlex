from __future__ import annotations

import stat
from pathlib import Path

from articlex.cache import CachePolicy, ResultCache
from articlex.models import Article, ResolveResult


def test_cache_round_trip_is_private(tmp_path: Path) -> None:
    cache = ResultCache(tmp_path)
    policy = CachePolicy(min_words=150, third_party=True, providers=())
    result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Synthetic",
            markdown="word " * 200,
            source_url="https://example.com/story",
            canonical_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )
    cache.store(result, policy)
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600

    loaded = cache.load(result.input_url, policy)
    assert loaded is not None
    assert loaded.cached is True
    assert loaded.article is not None
    assert loaded.article.title == "Synthetic"


def test_cache_corrects_existing_directory_permissions(tmp_path: Path) -> None:
    tmp_path.chmod(0o755)
    cache = ResultCache(tmp_path)
    result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Synthetic",
            markdown="word " * 200,
            source_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )
    cache.store(result, CachePolicy(min_words=150, third_party=False, providers=()))
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700


def test_cache_is_invalidated_when_access_mode_changes(tmp_path: Path) -> None:
    cache = ResultCache(tmp_path)
    authenticated = CachePolicy(
        min_words=150,
        third_party=True,
        providers=(),
        access_modes=("cookie",),
    )
    anonymous = CachePolicy(
        min_words=150,
        third_party=True,
        providers=(),
        access_modes=(),
    )
    result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Synthetic",
            markdown="word " * 200,
            source_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )
    cache.store(result, authenticated)

    assert cache.load(result.input_url, anonymous) is None


def test_cache_is_invalidated_when_policy_changes(tmp_path: Path) -> None:
    cache = ResultCache(tmp_path)
    stored_policy = CachePolicy(
        min_words=150,
        third_party=True,
        providers=("jina-reader",),
    )
    result = ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="jina-reader",
        article=Article(
            title="Synthetic",
            markdown="word " * 200,
            source_url="https://example.com/story",
            word_count=200,
            completeness="full",
        ),
    )
    cache.store(result, stored_policy)

    assert (
        cache.load(
            result.input_url,
            CachePolicy(min_words=250, third_party=False, providers=("direct",)),
        )
        is None
    )
