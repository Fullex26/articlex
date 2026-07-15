"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Never

from articlex import __version__
from articlex.auth import initialize_browser_profile
from articlex.errors import ArticlexError, ConfigurationError, InvalidURLError
from articlex.models import ResolveResult
from articlex.service import resolve_url

_EXIT_NO_COMPLETE = 2
_EXIT_INVALID_URL = 3
_EXIT_INTERNAL = 4


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise ConfigurationError(message)


def _parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="articlex",
        description="Resolve an article URL and print a complete, clean representation.",
    )
    parser.add_argument("url", nargs="?", help="Article URL; stdin is used when omitted")
    parser.add_argument("--json", action="store_true", help="Print structured JSON")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Print the best partial candidate when no complete article exists",
    )
    parser.add_argument("--no-cache", action="store_true", help="Bypass the local cache")
    parser.add_argument(
        "--no-evidence-archive",
        action="store_true",
        help="Do not read from or write to the local evidence archive",
    )
    parser.add_argument(
        "--no-third-party",
        action="store_true",
        help="Do not disclose the URL to reader or archive services",
    )
    parser.add_argument(
        "--cookie-file",
        type=Path,
        help="Netscape-format cookie file; prefer ARTICLEX_COOKIE_FILE for automation",
    )
    parser.add_argument(
        "--provider",
        action="append",
        dest="providers",
        help="Restrict to a provider name; may be supplied more than once",
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-request timeout")
    parser.add_argument(
        "--min-words",
        type=int,
        default=150,
        help="Minimum body words required before declaring an article complete",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="Print provider diagnostics to stderr",
    )
    parser.add_argument("--version", action="version", version=f"articlex {__version__}")
    return parser


def _auth_main(args: Sequence[str]) -> int:
    parser = _ArgumentParser(prog="articlex auth")
    parser.add_argument("site", choices=["ft"])
    try:
        parsed = parser.parse_args(list(args))
    except ConfigurationError as exc:
        print(f"articlex auth: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL
    try:
        profile = initialize_browser_profile(parsed.site)
    except ArticlexError as exc:
        print(f"articlex: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL
    print(f"Saved local browser session in {profile}")
    return 0


def _input_url(parsed_url: str | None) -> str:
    if parsed_url:
        return parsed_url
    if not sys.stdin.isatty():
        value = sys.stdin.read().strip()
        if value:
            return value.splitlines()[0].strip()
    raise InvalidURLError("provide an article URL as an argument or on stdin")


def _print_explanation(result: ResolveResult) -> None:
    for attempt in result.attempts:
        detail = attempt.error or (
            f"{attempt.word_count or 0} words, {attempt.completeness or attempt.status}"
        )
        print(f"{attempt.provider}: {attempt.status} — {detail}", file=sys.stderr)


def _failure_result(input_url: str | None, code: str, message: str) -> ResolveResult:
    return ResolveResult(
        ok=False,
        input_url=input_url or "",
        error_code=code,
        error_message=message,
    )


def _print_failure(result: ResolveResult, *, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"articlex: {result.error_message}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    if args and args[0] == "auth":
        return _auth_main(args[1:])

    parser = _parser()
    try:
        parsed = parser.parse_args(args)
    except ConfigurationError as exc:
        _print_failure(
            _failure_result(None, "CONFIGURATION_ERROR", str(exc)),
            json_mode="--json" in args,
        )
        return _EXIT_INTERNAL
    try:
        if parsed.timeout <= 0:
            raise ConfigurationError("timeout must be greater than zero")
        if parsed.min_words < 1:
            raise ConfigurationError("min-words must be at least one")
        url = _input_url(parsed.url)
        result = resolve_url(
            url,
            timeout=parsed.timeout,
            min_words=parsed.min_words,
            cookie_file=parsed.cookie_file,
            no_cache=parsed.no_cache,
            no_evidence_archive=parsed.no_evidence_archive,
            third_party=not parsed.no_third_party,
            provider_names=parsed.providers,
        )
    except InvalidURLError as exc:
        _print_failure(
            _failure_result(parsed.url, "INVALID_URL", str(exc)),
            json_mode=parsed.json,
        )
        return _EXIT_INVALID_URL
    except ArticlexError as exc:
        code = "CONFIGURATION_ERROR" if isinstance(exc, ConfigurationError) else "SETUP_ERROR"
        _print_failure(
            _failure_result(parsed.url, code, str(exc)),
            json_mode=parsed.json,
        )
        return _EXIT_INTERNAL
    except Exception:
        _print_failure(
            _failure_result(
                parsed.url,
                "INTERNAL_ERROR",
                "An unexpected internal error occurred",
            ),
            json_mode=parsed.json,
        )
        return _EXIT_INTERNAL

    if not result.ok and result.error_code == "UNKNOWN_PROVIDER":
        _print_failure(result, json_mode=parsed.json)
        return _EXIT_INTERNAL

    if parsed.explain:
        _print_explanation(result)
    if parsed.json:
        rendered = result
        if parsed.allow_partial and result.article and not result.ok:
            rendered = ResolveResult(
                ok=True,
                input_url=result.input_url,
                provider=result.provider,
                article=result.article,
                attempts=result.attempts,
                cached=result.cached,
            )
        print(json.dumps(rendered.to_dict(), ensure_ascii=False, indent=2))
        if not result.ok and not (parsed.allow_partial and result.article):
            return _EXIT_INTERNAL if result.error_code == "UNKNOWN_PROVIDER" else _EXIT_NO_COMPLETE
    elif result.ok and result.article:
        print(result.article.markdown)
    elif parsed.allow_partial and result.article:
        print(result.article.markdown)
        print(
            "articlex: warning: no complete representation was found; printed partial content",
            file=sys.stderr,
        )
        return 0
    else:
        print(
            f"articlex: {result.error_message or 'article retrieval failed'}",
            file=sys.stderr,
        )
        if not parsed.explain:
            _print_explanation(result)
        return _EXIT_NO_COMPLETE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
