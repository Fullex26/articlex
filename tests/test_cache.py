from __future__ import annotations

import stat
from pathlib import Path

from articlex.cache import ResultCache
from articlex.models import Article, ResolveResult


def test_cache_round_trip_is_private(tmp_path: Path) -> None:
    cache = ResultCache(tmp_path)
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
    cache.store(result)
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600

    loaded = cache.load(result.input_url)
    assert loaded is not None
    assert loaded.cached is True
    assert loaded.article is not None
    assert loaded.article.title == "Synthetic"
