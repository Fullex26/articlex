"""Bounded, ordered batch resolution primitives for autonomous callers."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from articlex.errors import InvalidURLError
from articlex.models import ResolveResult
from articlex.urls import normalize_url


class BatchInputError(ValueError):
    """Raised before resolution for invalid batch invocation input."""


_MAX_URL_LINE_CHARS = 2_048


def read_urls(text: str, *, max_items: int) -> list[str]:
    """Return non-empty URL lines without changing their input order."""
    if max_items < 1:
        raise BatchInputError("max-items must be at least one")
    urls: list[str] = []
    for line in text.splitlines():
        url = line.strip()
        if not url:
            continue
        if len(url) > _MAX_URL_LINE_CHARS:
            raise BatchInputError(f"URL exceeds maximum line length ({_MAX_URL_LINE_CHARS})")
        urls.append(url)
    if not urls:
        raise BatchInputError("provide at least one URL")
    if len(urls) > max_items:
        raise BatchInputError(f"batch exceeds max-items limit ({max_items})")
    return urls


def preflight_urls(urls: list[str]) -> dict[str, ResolveResult]:
    """Return syntactic URL failures without performing DNS or network resolution."""
    failures: dict[str, ResolveResult] = {}
    for url in urls:
        if url in failures:
            continue
        try:
            normalize_url(url)
        except InvalidURLError as exc:
            failures[url] = ResolveResult(
                ok=False,
                input_url=url,
                error_code="INVALID_URL",
                error_message=str(exc),
            )
    return failures


def resolve_batch(
    urls: list[str],
    *,
    resolve: Callable[..., ResolveResult],
    resolve_kwargs: dict[str, Any],
) -> list[ResolveResult]:
    """Resolve a bounded URL list sequentially after syntactic preflight."""
    memo = preflight_urls(urls)
    results: list[ResolveResult] = []
    for url in urls:
        if url not in memo:
            try:
                memo[url] = resolve(url, **resolve_kwargs)
            except InvalidURLError as exc:
                memo[url] = ResolveResult(
                    ok=False,
                    input_url=url,
                    error_code="INVALID_URL",
                    error_message=str(exc),
                )
            except Exception:
                memo[url] = ResolveResult(
                    ok=False,
                    input_url=url,
                    error_code="INTERNAL_ERROR",
                    error_message="An unexpected internal error occurred",
                )
        results.append(copy.deepcopy(memo[url]))
    return results
