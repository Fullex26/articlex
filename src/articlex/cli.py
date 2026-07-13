"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from articlex import __version__
from articlex.auth import initialize_browser_profile
from articlex.errors import ArticlexError, InvalidURLError
from articlex.models import ResolveResult
from articlex.service import resolve_url

_EXIT_NO_COMPLETE = 2
_EXIT_INVALID_URL = 3
_EXIT_INTERNAL = 4


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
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
    parser = argparse.ArgumentParser(prog="articlex auth")
    parser.add_argument("site", choices=["ft"])
    parsed = parser.parse_args(list(args))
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


def main(argv: Sequence[str] | None = None) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    if args and args[0] == "auth":
        return _auth_main(args[1:])

    parser = _parser()
    parsed = parser.parse_args(args)
    try:
        url = _input_url(parsed.url)
        result = resolve_url(
            url,
            timeout=parsed.timeout,
            min_words=parsed.min_words,
            cookie_file=parsed.cookie_file,
            no_cache=parsed.no_cache,
            third_party=not parsed.no_third_party,
            provider_names=parsed.providers,
        )
    except InvalidURLError as exc:
        if parsed.json:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "input_url": parsed.url,
                        "article": None,
                        "attempts": [],
                        "error": {"code": "INVALID_URL", "message": str(exc)},
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"articlex: {exc}", file=sys.stderr)
        return _EXIT_INVALID_URL
    except ArticlexError as exc:
        print(f"articlex: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL

    if parsed.explain:
        _print_explanation(result)
    if parsed.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        if not result.ok and not (parsed.allow_partial and result.article):
            return _EXIT_NO_COMPLETE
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
        _print_explanation(result)
        return _EXIT_NO_COMPLETE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
