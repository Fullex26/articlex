from __future__ import annotations

import json
from pathlib import Path

import pytest

from articlex import cli
from articlex.errors import InvalidURLError, RetrievalError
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

    assert __version__ == "0.1.4"


def success_result_for(url: str) -> ResolveResult:
    result = success_result()
    result.input_url = url
    assert result.article is not None
    result.article.source_url = url
    return result


def test_batch_jsonl_emits_one_result_per_input_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        return ResolveResult(
            ok=True,
            input_url=url,
            provider="direct",
            article=Article(
                title=url,
                markdown="word " * 200,
                source_url=url,
                word_count=200,
                completeness="full",
            ),
        )

    monkeypatch.setattr(cli, "resolve_url", resolve)
    monkeypatch.setattr(
        cli.sys,
        "stdin",
        type("Input", (), {"read": lambda self: "https://one.example\nhttps://two.example\n"})(),
    )

    assert cli.main(["batch", "--jsonl", "--no-third-party"]) == 0
    payloads = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [payload["input_url"] for payload in payloads] == [
        "https://one.example",
        "https://two.example",
    ]
    assert all(payload["ok"] is True for payload in payloads)


def test_batch_requires_jsonl(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["batch"]) == 4
    assert "--jsonl" in capsys.readouterr().err


def test_batch_rejects_closed_stdin_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli.sys, "stdin", None)

    assert cli.main(["batch", "--jsonl"]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "input" in captured.err


def test_batch_rejects_unresolvable_cookie_home_before_emitting_jsonl(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli.sys, "stdin", type("Input", (), {"read": lambda self: "https://one.example\n"})()
    )

    assert cli.main(["batch", "--jsonl", "--cookie-file", "~missing-user/cookies"]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cookie file" in captured.err


def test_batch_rejects_unknown_provider_before_emitting_jsonl(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    batch_input = type("Input", (), {"read": lambda self: "https://one.example\n"})()
    monkeypatch.setattr(cli.sys, "stdin", batch_input)
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl", "--provider", "not-real"]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "unknown provider" in captured.err.lower()


def test_batch_rejects_missing_cookie_file_before_emitting_jsonl(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    batch_input = type("Input", (), {"read": lambda self: "https://one.example\n"})()
    monkeypatch.setattr(cli.sys, "stdin", batch_input)
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl", "--cookie-file", str(tmp_path / "missing")]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cookie file" in captured.err


def test_batch_rejects_malformed_cookie_file_before_emitting_jsonl(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cookie_file = tmp_path / "invalid.cookies"
    cookie_file.write_text("not a Netscape cookie file")
    batch_input = type("Input", (), {"read": lambda self: "https://one.example\n"})()
    monkeypatch.setattr(cli.sys, "stdin", batch_input)
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl", "--cookie-file", str(cookie_file)]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cookie file" in captured.err


def test_batch_rejects_malformed_environment_cookie_file_before_emitting_jsonl(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cookie_file = tmp_path / "invalid-env.cookies"
    cookie_file.write_text("not a Netscape cookie file")
    monkeypatch.setenv("ARTICLEX_COOKIE_FILE", str(cookie_file))
    monkeypatch.setattr(
        cli.sys, "stdin", type("Input", (), {"read": lambda self: "https://one.example\n"})()
    )
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl"]) == 4
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cookie file" in captured.err


def test_batch_rejects_oversized_stdin_before_resolving(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class OversizedBuffer:
        def read(self, limit: int) -> bytes:
            assert limit > 0
            return b"x" * limit

    monkeypatch.setattr(cli.sys, "stdin", type("Input", (), {"buffer": OversizedBuffer()})())
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl"]) == 4
    assert "maximum input size" in capsys.readouterr().err


def test_batch_rejects_too_many_items_before_resolving(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    batch_input = type(
        "Input", (), {"read": lambda self: "https://one.example\nhttps://two.example\n"}
    )()
    monkeypatch.setattr(cli.sys, "stdin", batch_input)
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda *_args, **_kwargs: pytest.fail("must not resolve"),
    )

    assert cli.main(["batch", "--jsonl", "--max-items", "1"]) == 4
    assert "max-items" in capsys.readouterr().err


def test_batch_file_input_overrides_stdin(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_file = tmp_path / "urls.txt"
    input_file.write_text("https://one.example\n")
    monkeypatch.setattr(
        cli.sys,
        "stdin",
        type("Input", (), {"read": lambda self: "https://ignored.example\n"})(),
    )
    monkeypatch.setattr(
        cli,
        "resolve_url",
        lambda url, **_kwargs: success_result_for(url),
    )

    assert cli.main(["batch", "--jsonl", "--input", str(input_file)]) == 0
    payloads = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [payload["input_url"] for payload in payloads] == ["https://one.example"]


def test_batch_keeps_per_item_invalid_url_failure_and_continues(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        if url == "file:///private":
            raise InvalidURLError("URL must use http or https")
        return success_result_for(url)

    monkeypatch.setattr(cli, "resolve_url", resolve)
    batch_input = type(
        "Input", (), {"read": lambda self: "file:///private\nhttps://good.example\n"}
    )()
    monkeypatch.setattr(cli.sys, "stdin", batch_input)

    assert cli.main(["batch", "--jsonl"]) == 0
    payloads = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert payloads[0]["error"]["code"] == "INVALID_URL"
    assert payloads[1]["ok"] is True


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


def test_no_evidence_archive_does_not_update_search_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARTICLEX_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "resolve_url", lambda *_args, **_kwargs: success_result())

    assert cli.main(["https://example.com/story", "--no-evidence-archive"]) == 0
    assert not (tmp_path / "search" / "search.db").exists()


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
