from __future__ import annotations

import pytest

from articlex.batch import BatchInputError, read_urls, resolve_batch
from articlex.errors import InvalidURLError
from articlex.models import Article, ResolveResult


def _success(url: str) -> ResolveResult:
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


def test_resolve_batch_preserves_input_order_and_memoizes_exact_duplicates() -> None:
    calls: list[str] = []

    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        calls.append(url)
        return _success(url)

    results = resolve_batch(
        ["https://one.example", "https://two.example", "https://one.example"],
        resolve=resolve,
        resolve_kwargs={"timeout": 10.0},
    )

    assert [result.input_url for result in results] == [
        "https://one.example",
        "https://two.example",
        "https://one.example",
    ]
    assert calls == ["https://one.example", "https://two.example"]
    assert results[0] is not results[2]
    assert results[0].to_dict() == results[2].to_dict()


def test_resolve_batch_preflights_every_invalid_url_before_resolving_valid_urls() -> None:
    calls: list[str] = []

    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        calls.append(url)
        return _success(url)

    results = resolve_batch(
        ["https://good.example", "http://[", "https://later.example"],
        resolve=resolve,
        resolve_kwargs={},
    )

    assert calls == ["https://good.example", "https://later.example"]
    assert results[1].error_code == "INVALID_URL"


def test_resolve_batch_replays_memoized_invalid_url_as_independent_result() -> None:
    calls: list[str] = []

    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        calls.append(url)
        raise InvalidURLError("URL must use http or https")

    results = resolve_batch(
        ["file:///private", "file:///private"],
        resolve=resolve,
        resolve_kwargs={},
    )

    assert calls == []
    assert results[0] is not results[1]
    assert all(result.error_code == "INVALID_URL" for result in results)


def test_resolve_batch_converts_unexpected_per_item_errors_to_stable_result() -> None:
    def resolve(url: str, **_kwargs: object) -> ResolveResult:
        if url == "https://bad.example":
            raise RuntimeError("unexpected implementation failure")
        return _success(url)

    results = resolve_batch(
        ["https://bad.example", "https://good.example"],
        resolve=resolve,
        resolve_kwargs={},
    )

    assert results[0].ok is False
    assert results[0].error_code == "INTERNAL_ERROR"
    assert results[0].error_message == "An unexpected internal error occurred"
    assert results[1].ok is True


def test_resolve_batch_forwards_shared_policy_to_every_unique_url() -> None:
    calls: list[dict[str, object]] = []

    def resolve(url: str, **kwargs: object) -> ResolveResult:
        calls.append({"url": url, **kwargs})
        return _success(url)

    resolve_batch(
        ["https://one.example", "https://two.example"],
        resolve=resolve,
        resolve_kwargs={"third_party": False, "timeout": 12.0},
    )

    assert calls == [
        {"url": "https://one.example", "third_party": False, "timeout": 12.0},
        {"url": "https://two.example", "third_party": False, "timeout": 12.0},
    ]


def test_read_urls_discards_blank_lines_and_preserves_order() -> None:
    assert read_urls("\nhttps://one.example/story\n\nhttps://two.example/story\n", max_items=3) == [
        "https://one.example/story",
        "https://two.example/story",
    ]


def test_read_urls_rejects_input_above_bound() -> None:
    with pytest.raises(BatchInputError, match="max-items"):
        read_urls("https://one.example\nhttps://two.example\n", max_items=1)


def test_read_urls_rejects_overlong_line_before_retaining_it() -> None:
    with pytest.raises(BatchInputError, match="maximum line length"):
        read_urls(f"https://example.com/{'a' * 4096}\n", max_items=1)


def test_read_urls_rejects_non_positive_max_items() -> None:
    with pytest.raises(BatchInputError, match="max-items"):
        read_urls("https://one.example\n", max_items=0)


def test_read_urls_preserves_exact_duplicates() -> None:
    assert read_urls("https://one.example\nhttps://one.example\n", max_items=2) == [
        "https://one.example",
        "https://one.example",
    ]


def test_read_urls_rejects_empty_input() -> None:
    with pytest.raises(BatchInputError, match="at least one URL"):
        read_urls("\n\n", max_items=2)
