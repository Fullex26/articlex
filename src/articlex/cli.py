"""Command-line interface."""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Never

from articlex import __version__
from articlex.auth import initialize_browser_profile
from articlex.batch import BatchInputError, read_urls, resolve_batch
from articlex.errors import ArticlexError, ConfigurationError, InvalidURLError
from articlex.models import ResolveResult, SearchResult
from articlex.search import (
    LocalSearchIndex,
    SearchConfig,
    SearchOrchestrator,
    SearchProviderError,
    index_resolved_article,
)
from articlex.service import resolve_url

_EXIT_NO_COMPLETE = 2
_EXIT_INVALID_URL = 3
_EXIT_INTERNAL = 4
_MAX_BATCH_INPUT_BYTES = 64 * 1024
_BATCH_PROVIDER_NAMES = {
    "direct",
    "authenticated-browser",
    "jina-reader",
    "removepaywalls-proxy",
    "wayback",
    "archive-today",
}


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


def _batch_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="articlex batch",
        description="Resolve a bounded URL shortlist and emit one JSON result per input line.",
    )
    parser.add_argument("--jsonl", action="store_true", help="Emit one JSON result per input line")
    parser.add_argument("--input", type=Path, help="Read one URL per line from a file")
    parser.add_argument(
        "--max-items",
        type=int,
        default=20,
        help="Maximum input URLs (default: 20)",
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
        help="Do not disclose URLs to reader or archive services",
    )
    parser.add_argument("--cookie-file", type=Path, help="Netscape-format cookie file")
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
        help="Minimum words required before declaring an article complete",
    )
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


def _read_batch_input(input_file: Path | None) -> str:
    payload: bytes | str | Any
    if input_file is not None:
        with input_file.open("rb") as handle:
            payload = handle.read(_MAX_BATCH_INPUT_BYTES + 1)
    else:
        if sys.stdin is None:
            raise BatchInputError("batch input is unavailable")
        stream = getattr(sys.stdin, "buffer", sys.stdin)
        try:
            payload = stream.read(_MAX_BATCH_INPUT_BYTES + 1)
        except TypeError:
            payload = stream.read()
        except (AttributeError, OSError, ValueError) as exc:
            raise BatchInputError("batch input is unavailable") from exc
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    if not isinstance(payload, bytes):
        raise BatchInputError("batch input must be text")
    if len(payload) > _MAX_BATCH_INPUT_BYTES:
        raise BatchInputError(f"batch exceeds maximum input size ({_MAX_BATCH_INPUT_BYTES} bytes)")
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BatchInputError("batch input must be UTF-8") from exc


def _validate_batch_cookie_file(cookie_file: Path | None) -> None:
    if cookie_file is None:
        return
    if not cookie_file.is_file():
        raise ConfigurationError(f"cookie file does not exist: {cookie_file}")
    jar = http.cookiejar.MozillaCookieJar(str(cookie_file))
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError) as exc:
        raise ConfigurationError(f"could not read Netscape cookie file: {cookie_file}") from exc


def _batch_main(args: Sequence[str]) -> int:
    parser = _batch_parser()
    try:
        parsed = parser.parse_args(list(args))
        if not parsed.jsonl:
            raise ConfigurationError("batch requires --jsonl")
        if parsed.timeout <= 0:
            raise ConfigurationError("timeout must be greater than zero")
        if parsed.min_words < 1:
            raise ConfigurationError("min-words must be at least one")
        requested_providers = set(parsed.providers or ())
        unknown_providers = requested_providers - _BATCH_PROVIDER_NAMES
        if unknown_providers:
            raise ConfigurationError(f"unknown provider: {', '.join(sorted(unknown_providers))}")
        if parsed.no_third_party and requested_providers - {"direct", "authenticated-browser"}:
            raise ConfigurationError("third-party providers require third-party retrieval")
        configured_cookie = parsed.cookie_file or os.environ.get("ARTICLEX_COOKIE_FILE")
        try:
            cookie_path = Path(configured_cookie).expanduser() if configured_cookie else None
        except RuntimeError as exc:
            raise ConfigurationError("could not resolve cookie file path") from exc
        _validate_batch_cookie_file(cookie_path)
        urls = read_urls(_read_batch_input(parsed.input), max_items=parsed.max_items)
    except (BatchInputError, ConfigurationError, OSError) as exc:
        print(f"articlex batch: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL

    results = resolve_batch(
        urls,
        resolve=resolve_url,
        resolve_kwargs={
            "timeout": parsed.timeout,
            "min_words": parsed.min_words,
            "cookie_file": parsed.cookie_file,
            "no_cache": parsed.no_cache,
            "no_evidence_archive": parsed.no_evidence_archive,
            "third_party": not parsed.no_third_party,
            "provider_names": parsed.providers,
        },
    )
    for result in results:
        print(json.dumps(result.to_dict(), ensure_ascii=False))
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


def _search_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="articlex search",
        description="Search for articles across web and local indexes.",
    )
    parser.add_argument("query", nargs="?", help="Search query; stdin is used when omitted")
    parser.add_argument("--limit", "-n", type=int, default=10, help="Maximum results (default: 10)")
    parser.add_argument(
        "--providers",
        default="local,serper",
        help="Comma-separated provider list (default: local,serper)",
    )
    parser.add_argument(
        "--resolve", "-r", action="store_true", help="Resolve each result URL to full article"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-article resolution timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--no-third-party",
        action="store_true",
        help="Do not disclose result URLs to reader or archive services during resolution",
    )
    parser.add_argument("--json", action="store_true", help="Print structured JSON")
    parser.add_argument("--no-local", action="store_true", help="Skip the local FTS5 index")
    return parser


def _search_input(query: str | None) -> str | None:
    if query:
        return query
    try:
        if sys.stdin.isatty():
            return None
        value = sys.stdin.read().strip()
        if value:
            return value.splitlines()[0].strip()
    except (OSError, AttributeError, ValueError):
        pass
    return None


def _search_main(args: Sequence[str]) -> int:
    parser = _search_parser()
    try:
        parsed = parser.parse_args(list(args))
    except ConfigurationError as exc:
        if "--json" in args:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": {"code": "CONFIGURATION_ERROR", "message": str(exc)},
                    }
                )
            )
        else:
            print(f"articlex search: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL

    query = _search_input(parsed.query)
    if not query:
        print("articlex search: provide a search query as an argument or on stdin", file=sys.stderr)
        return _EXIT_INTERNAL
    if parsed.limit < 1:
        message = "limit must be at least one"
        if parsed.json:
            print(
                json.dumps(
                    {"ok": False, "error": {"code": "CONFIGURATION_ERROR", "message": message}}
                )
            )
        else:
            print(f"articlex search: {message}", file=sys.stderr)
        return _EXIT_INTERNAL
    if parsed.timeout <= 0:
        message = "timeout must be greater than zero"
        if parsed.json:
            print(
                json.dumps(
                    {"ok": False, "error": {"code": "CONFIGURATION_ERROR", "message": message}}
                )
            )
        else:
            print(f"articlex search: {message}", file=sys.stderr)
        return _EXIT_INTERNAL

    providers = [p.strip() for p in parsed.providers.split(",") if p.strip()]
    if parsed.no_local:
        providers = [p for p in providers if p != "local"]

    try:
        local_index = None if parsed.no_local else LocalSearchIndex()
    except (OSError, SearchProviderError) as exc:
        if parsed.json:
            print(
                json.dumps(
                    {"ok": False, "error": {"code": "SEARCH_PROVIDER_ERROR", "message": str(exc)}}
                )
            )
        else:
            print(f"articlex search: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL
    config = SearchConfig(
        local_index=local_index,
        max_results=parsed.limit,
        provider_order=tuple(providers),
    )
    orchestrator = SearchOrchestrator(config)
    try:
        results = orchestrator.search(query, limit=parsed.limit, providers=providers)
    except SearchProviderError as exc:
        if parsed.json:
            print(
                json.dumps(
                    {"ok": False, "error": {"code": "SEARCH_PROVIDER_ERROR", "message": str(exc)}}
                )
            )
        else:
            print(f"articlex search: {exc}", file=sys.stderr)
        return _EXIT_INTERNAL

    if parsed.resolve:
        resolved: list[dict[str, Any]] = []
        for result in results:
            art_result = resolve_url(
                result.url,
                timeout=parsed.timeout,
                min_words=150,
                third_party=not parsed.no_third_party,
            )
            if art_result.ok and art_result.article:
                resolved.append(
                    {
                        "search": result.to_dict(),
                        "article": art_result.article.to_dict(),
                    }
                )
                if local_index is not None:
                    index_resolved_article(
                        url=result.url,
                        title=result.title,
                        body=art_result.article.markdown,
                        provider=result.source,
                        index=local_index,
                    )
            else:
                resolved.append(
                    {
                        "search": result.to_dict(),
                        "article": None,
                        "error": art_result.error_message,
                    }
                )
        if parsed.json:
            print(json.dumps(resolved, ensure_ascii=False, indent=2))
        else:
            _print_search_results(results)
            print(file=sys.stderr)
            _print_resolved_summary(resolved)
        return 0

    if parsed.json:
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        _print_search_results(results)
    return 0


def _print_search_results(results: list[SearchResult]) -> None:
    if not results:
        print("articlex search: no results found", file=sys.stderr)
        return
    for i, result in enumerate(results, 1):
        source_tag = f"[{result.source}]"
        print(f"{i:>3}. {source_tag:>8} {result.title}")
        print(f"     {result.url}")
        if result.snippet:
            print(f"     {result.snippet[:200]}")
        print()


def _print_resolved_summary(resolved: list[dict[str, Any]]) -> None:
    ok = sum(1 for r in resolved if r.get("article") is not None)
    failed = len(resolved) - ok
    print(f"Resolved: {ok} ok, {failed} failed", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    if args and args[0] == "auth":
        return _auth_main(args[1:])
    if args and args[0] == "batch":
        return _batch_main(args[1:])
    if args and args[0] == "search":
        return _search_main(args[1:])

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

    # Auto-index successful resolutions into the local FTS5 search index
    if result.ok and result.article and not parsed.no_cache and not parsed.no_evidence_archive:
        try:
            from articlex.search import LocalSearchIndex, index_resolved_article

            _local_index = LocalSearchIndex()
            index_resolved_article(
                url=result.input_url,
                title=result.article.title,
                body=result.article.markdown,
                provider=result.provider or "direct",
                index=_local_index,
            )
            _local_index.close()
        except Exception:
            pass  # Best-effort: don't fail the CLI if indexing fails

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
