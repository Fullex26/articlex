"""Private, content-addressed storage for complete public article evidence."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from articlex.errors import RetrievalError
from articlex.extract import is_obfuscated_article_body
from articlex.models import EvidenceSnapshot, ResolveResult

_ARCHIVE_SCHEMA_VERSION = 2
_RETENTION_POLICY_VERSION = 1
_ARCHIVABLE_PROVIDERS = {"direct"}


@dataclass(frozen=True, slots=True)
class RetentionEligibility:
    """Explicit decision made before an evidence snapshot is persisted."""

    eligible: bool
    access_class: Literal["direct_public"]
    reason: str
    policy_version: int = _RETENTION_POLICY_VERSION


_DEFAULT_ELIGIBILITY = RetentionEligibility(
    eligible=True,
    access_class="direct_public",
    reason="direct unauthenticated public provider result",
)


@dataclass(frozen=True, slots=True)
class EvidencePolicy:
    """Constraints an invocation imposes on an evidence-archive hit."""

    min_words: int
    third_party: bool
    providers: frozenset[str]

    def allows(self, snapshot: EvidenceSnapshot) -> bool:
        if snapshot.provider != "direct":
            return False
        if self.providers and snapshot.provider not in self.providers:
            return False
        return snapshot.article.word_count >= self.min_words and not is_obfuscated_article_body(
            snapshot.article.markdown
        )


class EvidenceArchive:
    """Append-only local snapshots of anonymously resolved full articles."""

    def __init__(
        self,
        root: Path,
        *,
        now: Callable[[], str],
    ) -> None:
        self.root = root
        self.snapshots_dir = root / "snapshots"
        self.urls_dir = root / "urls"
        self._now = now
        self._ensure_private_dir(self.root)
        self._ensure_private_dir(self.snapshots_dir)
        self._ensure_private_dir(self.urls_dir)

    @staticmethod
    def _ensure_private_dir(path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.chmod(0o700)

    @staticmethod
    def _snapshot_id(snapshot: EvidenceSnapshot) -> str:
        identity = snapshot.to_dict().copy()
        identity.pop("snapshot_id")
        serialized = json.dumps(
            identity,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def index_path(self, url: str) -> Path:
        key = hashlib.sha256(url.encode()).hexdigest()
        return self.urls_dir / f"{key}.json"

    @staticmethod
    def _write_private_json(destination: Path, value: dict[str, object]) -> None:
        serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(f"{serialized}\n")
        temporary.chmod(0o600)
        temporary.replace(destination)
        destination.chmod(0o600)

    def _add_url_index(self, url: str, snapshot_id: str) -> None:
        destination = self.index_path(url)
        snapshot_ids: list[str] = []
        if destination.is_file():
            try:
                existing = json.loads(destination.read_text())
                candidate_ids = existing.get("snapshot_ids", [])
                if (
                    existing.get("schema_version") != _ARCHIVE_SCHEMA_VERSION
                    or not isinstance(candidate_ids, list)
                    or not all(
                        isinstance(item, str) and self._is_snapshot_id(item)
                        for item in candidate_ids
                    )
                ):
                    return
                snapshot_ids = candidate_ids
            except (json.JSONDecodeError, OSError, AttributeError):
                return
        if snapshot_id not in snapshot_ids:
            snapshot_ids.append(snapshot_id)
        self._write_private_json(
            destination,
            {
                "schema_version": _ARCHIVE_SCHEMA_VERSION,
                "snapshot_ids": snapshot_ids,
            },
        )

    @staticmethod
    def _is_snapshot_id(value: str) -> bool:
        return len(value) == 64 and all(character in "0123456789abcdef" for character in value)

    @staticmethod
    def _parse_snapshot(value: object) -> EvidenceSnapshot:
        required = {
            "schema_version",
            "snapshot_id",
            "captured_at",
            "input_url",
            "canonical_url",
            "provider",
            "access_class",
            "retention_policy_version",
            "retention_reason",
            "access_mode",
            "article",
            "attempts",
        }
        if not isinstance(value, dict) or set(value) != required:
            raise ValueError("invalid evidence snapshot schema")
        if not isinstance(value["article"], dict) or not isinstance(value["attempts"], list):
            raise ValueError("invalid evidence snapshot payload")
        if not all(isinstance(item, dict) for item in value["attempts"]):
            raise ValueError("invalid evidence attempts")
        return EvidenceSnapshot.from_dict(value)

    def load(self, url: str, policy: EvidencePolicy | None = None) -> EvidenceSnapshot | None:
        policy = policy or EvidencePolicy(min_words=1, third_party=True, providers=frozenset())
        destination = self.index_path(url)
        try:
            index = json.loads(destination.read_text())
            if index.get("schema_version") != _ARCHIVE_SCHEMA_VERSION:
                return None
            snapshot_ids = index.get("snapshot_ids")
            if not isinstance(snapshot_ids, list) or not all(
                isinstance(item, str) and self._is_snapshot_id(item) for item in snapshot_ids
            ):
                return None
        except (json.JSONDecodeError, OSError, AttributeError):
            return None

        for snapshot_id in reversed(snapshot_ids):
            path = self.snapshots_dir / f"{snapshot_id}.json"
            try:
                snapshot = self._parse_snapshot(json.loads(path.read_text()))
            except (json.JSONDecodeError, OSError, TypeError, ValueError, KeyError):
                continue
            if (
                snapshot.schema_version == _ARCHIVE_SCHEMA_VERSION
                and snapshot.snapshot_id == snapshot_id
                and self._snapshot_id(snapshot) == snapshot_id
                and snapshot.access_class == "direct_public"
                and snapshot.retention_policy_version == _RETENTION_POLICY_VERSION
                and snapshot.article.completeness == "full"
                and policy.allows(snapshot)
                and url in {snapshot.input_url, snapshot.canonical_url}
            ):
                return snapshot
        return None

    def store(
        self,
        result: ResolveResult,
        *,
        eligibility: RetentionEligibility = _DEFAULT_ELIGIBILITY,
    ) -> EvidenceSnapshot | None:
        if not eligibility.eligible:
            return None
        if result.provider not in _ARCHIVABLE_PROVIDERS:
            return None
        if not result.ok or result.article is None or result.provider is None:
            raise RetrievalError("only successful article results can be archived")
        if result.article.completeness != "full":
            raise RetrievalError("only complete articles can be archived")
        if is_obfuscated_article_body(result.article.markdown):
            raise RetrievalError("obfuscated article bodies cannot be archived")

        canonical_url = result.article.canonical_url or result.article.source_url
        snapshot = EvidenceSnapshot(
            snapshot_id="",
            schema_version=_ARCHIVE_SCHEMA_VERSION,
            captured_at=self._now(),
            input_url=result.input_url,
            canonical_url=canonical_url,
            provider=result.provider,
            article=result.article,
            access_class=eligibility.access_class,
            retention_policy_version=eligibility.policy_version,
            retention_reason=eligibility.reason,
            attempts=result.attempts,
        )
        snapshot.snapshot_id = self._snapshot_id(snapshot)
        destination = self.snapshots_dir / f"{snapshot.snapshot_id}.json"
        serialized = json.dumps(
            snapshot.to_dict(),
            ensure_ascii=False,
            sort_keys=True,
        )
        payload = f"{serialized}\n".encode()
        try:
            descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if not destination.is_file():
                raise OSError("evidence snapshot path is not a regular file") from None
            destination.chmod(0o600)
            self._add_url_index(snapshot.input_url, snapshot.snapshot_id)
            self._add_url_index(snapshot.canonical_url, snapshot.snapshot_id)
            return snapshot
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
        self._add_url_index(snapshot.input_url, snapshot.snapshot_id)
        self._add_url_index(snapshot.canonical_url, snapshot.snapshot_id)
        return snapshot
