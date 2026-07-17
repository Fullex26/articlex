"""Serializable article resolution models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Completeness = Literal["full", "partial", "blocked"]


@dataclass(slots=True)
class Article:
    title: str
    markdown: str
    source_url: str
    canonical_url: str | None = None
    author: str | None = None
    published_at: str | None = None
    word_count: int = 0
    completeness: Completeness = "partial"
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> Article:
        return cls(**value)


@dataclass(slots=True)
class Attempt:
    provider: str
    status: str
    url: str | None = None
    final_url: str | None = None
    http_status: int | None = None
    duration_ms: int | None = None
    error: str | None = None
    word_count: int | None = None
    completeness: Completeness | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> Attempt:
        return cls(**value)


@dataclass(slots=True)
class ProviderResult:
    provider: str
    requested_url: str
    attempt: Attempt
    article: Article | None = None


@dataclass(slots=True)
class EvidenceSnapshot:
    """Immutable local record of a complete public article representation."""

    snapshot_id: str
    captured_at: str
    input_url: str
    canonical_url: str
    provider: str
    article: Article
    access_class: Literal["direct_public"] = "direct_public"
    retention_policy_version: int = 1
    retention_reason: str = "direct public provider result"
    attempts: list[Attempt] = field(default_factory=list)
    schema_version: int = 1
    access_mode: Literal["public"] = "public"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "snapshot_id": self.snapshot_id,
            "captured_at": self.captured_at,
            "input_url": self.input_url,
            "canonical_url": self.canonical_url,
            "provider": self.provider,
            "access_class": self.access_class,
            "retention_policy_version": self.retention_policy_version,
            "retention_reason": self.retention_reason,
            "access_mode": self.access_mode,
            "article": self.article.to_dict(),
            "attempts": [attempt.to_dict() for attempt in self.attempts],
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> EvidenceSnapshot:
        return cls(
            schema_version=int(value["schema_version"]),
            snapshot_id=str(value["snapshot_id"]),
            captured_at=str(value["captured_at"]),
            input_url=str(value["input_url"]),
            canonical_url=str(value["canonical_url"]),
            provider=str(value["provider"]),
            access_class=value["access_class"],
            retention_policy_version=int(value["retention_policy_version"]),
            retention_reason=str(value["retention_reason"]),
            access_mode=value["access_mode"],
            article=Article.from_dict(value["article"]),
            attempts=[Attempt.from_dict(item) for item in value.get("attempts", [])],
        )


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A single search result from any provider."""

    url: str
    title: str
    snippet: str
    source: str  # "brave", "tavily", "local"
    rank: float = 0.0  # 0.0 to 1.0
    published: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ResolveResult:
    ok: bool
    input_url: str
    provider: str | None = None
    article: Article | None = None
    attempts: list[Attempt] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "input_url": self.input_url,
            "provider": self.provider,
            "article": self.article.to_dict() if self.article else None,
            "attempts": [attempt.to_dict() for attempt in self.attempts],
            "error": (
                {"code": self.error_code, "message": self.error_message}
                if self.error_code
                else None
            ),
            "cached": self.cached,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ResolveResult:
        error = value.get("error") or {}
        return cls(
            ok=bool(value["ok"]),
            input_url=str(value["input_url"]),
            provider=value.get("provider"),
            article=Article.from_dict(value["article"]) if value.get("article") else None,
            attempts=[Attempt.from_dict(item) for item in value.get("attempts", [])],
            error_code=error.get("code"),
            error_message=error.get("message"),
            cached=bool(value.get("cached", False)),
        )
