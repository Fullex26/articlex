from __future__ import annotations

import os
from pathlib import Path

import pytest

from articlex.service import resolve_url

TARGET = "https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a"
FORBIDDEN_SHELL_MARKERS = (
    "subscribe to unlock",
    "available exclusively to subscribers",
    "subscribe for access",
    "security verification",
    "verify you are human",
    "one more step",
)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("ARTICLEX_RUN_LIVE") != "1",
    reason="set ARTICLEX_RUN_LIVE=1 to run network acceptance tests",
)
def test_target_ft_article_fails_closed_without_authentication(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
    monkeypatch.delenv("ARTICLEX_COOKIE_FILE", raising=False)
    result = resolve_url(TARGET, no_cache=True, timeout=45)
    assert result.ok is False
    assert result.error_code == "NO_COMPLETE_REPRESENTATION"
    assert result.article is None or result.article.completeness != "full"
    assert not any(attempt.status == "success" for attempt in result.attempts)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("ARTICLEX_RUN_FT_AUTH") != "1",
    reason="set ARTICLEX_RUN_FT_AUTH=1 with a legitimate local FT session",
)
def test_target_ft_article_is_complete_with_authenticated_session() -> None:
    result = resolve_url(TARGET, no_cache=True, timeout=45)
    assert result.ok, result.to_dict()
    assert result.article is not None
    assert result.article.completeness == "full"
    assert result.article.word_count >= 250
    assert "Dubai plans new port" in result.article.title
    combined = f"{result.article.title}\n{result.article.markdown}".lower()
    assert not any(marker in combined for marker in FORBIDDEN_SHELL_MARKERS)
    assert result.provider
    assert result.attempts
    assert result.attempts[-1].status == "success"
