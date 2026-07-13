from __future__ import annotations

import os

import pytest

from articlex.service import resolve_url

TARGET = "https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a"

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("ARTICLEX_RUN_LIVE") != "1",
        reason="set ARTICLEX_RUN_LIVE=1 to run network acceptance tests",
    ),
]


def test_target_ft_article_is_complete() -> None:
    result = resolve_url(TARGET, no_cache=True, timeout=45)
    assert result.ok, result.to_dict()
    assert result.article is not None
    assert result.article.completeness == "full"
    assert result.article.word_count >= 250
    assert "Dubai plans new port" in result.article.title
