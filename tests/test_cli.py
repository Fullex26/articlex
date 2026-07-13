from __future__ import annotations

import json

import pytest

from articlex import cli
from articlex.models import Article, ResolveResult


def success_result() -> ResolveResult:
    article = Article(
        title="Synthetic",
        markdown="# Synthetic\n\nComplete article body.",
        source_url="https://example.com/story",
        canonical_url="https://example.com/story",
        word_count=300,
        completeness="full",
    )
    return ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=article,
    )


def test_bare_url_prints_markdown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: success_result())
    assert cli.main(["https://example.com/story"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "# Synthetic\n\nComplete article body.\n"
    assert captured.err == ""


def test_json_mode_is_machine_readable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: success_result())
    assert cli.main(["https://example.com/story", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["provider"] == "direct"
    assert payload["article"]["completeness"] == "full"


def test_json_failure_uses_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    failed = ResolveResult(
        ok=False,
        input_url="https://example.com/story",
        error_code="NO_COMPLETE_REPRESENTATION",
        error_message="No complete accessible representation was found",
    )
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: failed)
    assert cli.main(["https://example.com/story", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "NO_COMPLETE_REPRESENTATION"


def test_stdin_url_is_supported(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_stdin = type(
        "Input",
        (),
        {
            "isatty": lambda self: False,
            "read": lambda self: "https://example.com/story\n",
        },
    )()
    monkeypatch.setattr(cli.sys, "stdin", fake_stdin)
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: success_result())
    assert cli.main([]) == 0
    assert capsys.readouterr().out.startswith("# Synthetic")
