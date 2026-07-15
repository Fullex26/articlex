from __future__ import annotations

import json

import pytest

from articlex import cli
from articlex.errors import RetrievalError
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


def test_version_matches_project_metadata() -> None:
    from articlex import __version__

    assert __version__ == "0.1.1"


def test_no_evidence_archive_reaches_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def resolve(*_args: object, **kwargs: object) -> ResolveResult:
        received.update(kwargs)
        return success_result()

    monkeypatch.setattr(cli, "resolve_url", resolve)

    assert cli.main(["https://example.com/story", "--no-evidence-archive"]) == 0
    assert received["no_evidence_archive"] is True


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


def test_invalid_url_json_uses_the_stable_result_schema(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["file:///etc/passwd", "--json"]) == 3
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {
        "ok",
        "input_url",
        "provider",
        "article",
        "attempts",
        "error",
        "cached",
    }
    assert payload["error"]["code"] == "INVALID_URL"


def test_setup_error_in_json_mode_emits_json_and_exit_four(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*_args: object, **_kwargs: object) -> ResolveResult:
        raise RetrievalError("cookie file does not exist")

    monkeypatch.setattr(cli, "resolve_url", fail)
    assert cli.main(["https://example.com/story", "--json"]) == 4
    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["error"]["code"] == "SETUP_ERROR"


def test_unexpected_failure_in_json_mode_uses_internal_error_contract(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*_args: object, **_kwargs: object) -> ResolveResult:
        raise RuntimeError("programming defect")

    monkeypatch.setattr(cli, "resolve_url", fail)
    assert cli.main(["https://example.com/story", "--json"]) == 4
    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["input_url"] == "https://example.com/story"
    assert payload["error"]["code"] == "INTERNAL_ERROR"
    assert "programming defect" not in payload["error"]["message"]


def test_auth_parse_error_exits_four(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["auth", "unsupported"]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "invalid choice" in captured.err


def test_parse_error_does_not_guess_option_value_as_input_url(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["--provider", "direct", "--timeout", "nope", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["input_url"] == ""


def test_unknown_provider_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    failed = ResolveResult(
        ok=False,
        input_url="https://example.com/story",
        error_code="UNKNOWN_PROVIDER",
        error_message="Unknown provider",
    )
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: failed)
    assert cli.main(["https://example.com/story", "--json"]) == 4
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "UNKNOWN_PROVIDER"


def test_invalid_numeric_option_is_a_configuration_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["https://example.com/story", "--timeout", "-1", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "CONFIGURATION_ERROR"


def test_argparse_type_error_uses_json_configuration_contract(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["https://example.com/story", "--timeout", "nope", "--json"]) == 4
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["error"]["code"] == "CONFIGURATION_ERROR"


def test_unknown_provider_in_markdown_mode_exits_four(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    failed = ResolveResult(
        ok=False,
        input_url="https://example.com/story",
        error_code="UNKNOWN_PROVIDER",
        error_message="Unknown provider",
    )
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: failed)
    assert cli.main(["https://example.com/story"]) == 4
    assert "Unknown provider" in capsys.readouterr().err


def test_allow_partial_json_reports_successful_delivery(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    partial = success_result()
    assert partial.article is not None
    partial.ok = False
    partial.article.completeness = "partial"
    partial.error_code = "NO_COMPLETE_REPRESENTATION"
    partial.error_message = "No complete accessible representation was found"
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: partial)
    assert cli.main(["https://example.com/story", "--json", "--allow-partial"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["error"] is None
    assert payload["article"]["completeness"] == "partial"


def test_allow_partial_markdown_prints_warning_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    partial = success_result()
    assert partial.article is not None
    partial.ok = False
    partial.article.completeness = "partial"
    partial.error_code = "NO_COMPLETE_REPRESENTATION"
    partial.error_message = "No complete accessible representation was found"
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: partial)
    assert cli.main(["https://example.com/story", "--allow-partial"]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("# Synthetic")
    assert "printed partial content" in captured.err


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
