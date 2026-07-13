from __future__ import annotations

from dataclasses import replace

from articlex.models import Article, Attempt, ProviderResult
from articlex.resolver import Resolver


def article(words: int, completeness: str = "full") -> Article:
    body = "word " * words
    return Article(
        title="Synthetic",
        markdown=body.strip(),
        source_url="https://example.com/story",
        canonical_url="https://example.com/story",
        word_count=words,
        completeness=completeness,
    )


class StubProvider:
    def __init__(self, name: str, result: ProviderResult) -> None:
        self.name = name
        self.result = result

    def retrieve(self, url: str) -> ProviderResult:
        return replace(self.result, provider=self.name, requested_url=url)


def test_resolver_rejects_partial_and_selects_complete_candidate() -> None:
    resolver = Resolver(
        providers=[
            StubProvider(
                "direct",
                ProviderResult(
                    provider="direct",
                    requested_url="",
                    article=article(80, "partial"),
                    attempt=Attempt(provider="direct", status="partial"),
                ),
            ),
            StubProvider(
                "reader",
                ProviderResult(
                    provider="reader",
                    requested_url="",
                    article=article(450),
                    attempt=Attempt(provider="reader", status="success"),
                ),
            ),
        ]
    )
    result = resolver.resolve("https://example.com/story")
    assert result.ok is True
    assert result.provider == "reader"
    assert [attempt.status for attempt in result.attempts] == ["partial", "success"]


def test_resolver_returns_diagnostics_when_no_full_candidate() -> None:
    resolver = Resolver(
        providers=[
            StubProvider(
                "direct",
                ProviderResult(
                    provider="direct",
                    requested_url="",
                    article=article(50, "blocked"),
                    attempt=Attempt(provider="direct", status="blocked", error="paywall"),
                ),
            )
        ]
    )
    result = resolver.resolve("https://example.com/story")
    assert result.ok is False
    assert result.error_code == "NO_COMPLETE_REPRESENTATION"
    assert result.attempts[0].error == "paywall"
