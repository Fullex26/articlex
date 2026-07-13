"""Provider orchestration and candidate selection."""

from __future__ import annotations

from articlex.errors import ArticlexError
from articlex.models import Article, Attempt, ResolveResult
from articlex.providers import Provider


class Resolver:
    def __init__(self, *, providers: list[Provider]) -> None:
        self.providers = providers

    def resolve(self, url: str) -> ResolveResult:
        attempts: list[Attempt] = []
        best_partial: tuple[str, Article] | None = None

        for provider in self.providers:
            try:
                candidate = provider.retrieve(url)
            except ArticlexError as exc:
                attempts.append(
                    Attempt(
                        provider=provider.name,
                        status="error",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue
            attempts.append(candidate.attempt)
            article = candidate.article
            if article is None or candidate.attempt.status not in {"success", "partial"}:
                continue
            if article.completeness == "full" and candidate.attempt.status == "success":
                return ResolveResult(
                    ok=True,
                    input_url=url,
                    provider=candidate.provider,
                    article=article,
                    attempts=attempts,
                )
            if article.completeness == "partial" and (
                best_partial is None or article.word_count > best_partial[1].word_count
            ):
                best_partial = (candidate.provider, article)

        return ResolveResult(
            ok=False,
            input_url=url,
            provider=best_partial[0] if best_partial else None,
            article=best_partial[1] if best_partial else None,
            attempts=attempts,
            error_code="NO_COMPLETE_REPRESENTATION",
            error_message="No complete accessible representation was found",
        )
