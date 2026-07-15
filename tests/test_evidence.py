from __future__ import annotations

import json
import stat
from pathlib import Path

from articlex.evidence import EvidenceArchive, EvidencePolicy
from articlex.models import Article, Attempt, EvidenceSnapshot, ResolveResult


def complete_result() -> ResolveResult:
    return ResolveResult(
        ok=True,
        input_url="https://example.com/story",
        provider="direct",
        article=Article(
            title="Synthetic article",
            markdown="A complete public representation.",
            source_url="https://example.com/story",
            canonical_url="https://example.com/canonical-story",
            word_count=5,
            completeness="full",
        ),
        attempts=[Attempt(provider="direct", status="success", http_status=200)],
    )


def test_evidence_archive_fails_closed_on_tampered_snapshot(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    snapshot = archive.store(complete_result())
    assert snapshot is not None
    snapshot_path = archive.snapshots_dir / f"{snapshot.snapshot_id}.json"
    payload = json.loads(snapshot_path.read_text())
    payload["article"]["markdown"] = "tampered"
    snapshot_path.write_text(json.dumps(payload))

    assert archive.load("https://example.com/story") is None


def test_evidence_archive_respects_provider_and_word_policy(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    snapshot = archive.store(complete_result())
    assert snapshot is not None

    assert (
        archive.load(
            "https://example.com/story",
            EvidencePolicy(min_words=400, third_party=False, providers=frozenset()),
        )
        is None
    )
    assert (
        archive.load(
            "https://example.com/story",
            EvidencePolicy(min_words=1, third_party=False, providers=frozenset({"jina-reader"})),
        )
        is None
    )


def test_evidence_archive_rejects_path_like_snapshot_ids(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    index_path = archive.index_path("https://example.com/story")
    index_path.write_text(json.dumps({"schema_version": 1, "snapshot_ids": ["../../outside"]}))

    assert EvidenceArchive._is_snapshot_id("../../outside") is False
    assert archive.load("https://example.com/story") is None


def test_evidence_archive_rejects_third_party_provider_results(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    result = complete_result()
    result.provider = "jina-reader"

    assert archive.store(result) is None
    assert list((tmp_path / "snapshots").glob("*.json")) == []


def test_evidence_archive_loads_latest_snapshot_by_input_or_canonical_url(
    tmp_path: Path,
) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    stored = archive.store(complete_result())

    assert archive.load("https://example.com/story") == stored
    assert archive.load("https://example.com/canonical-story") == stored


def test_evidence_archive_fails_closed_on_corrupt_url_index(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    archive.store(complete_result())
    index_path = archive.index_path("https://example.com/story")
    index_path.write_text("not json")

    assert archive.load("https://example.com/story") is None


def test_evidence_snapshot_round_trips_with_provenance() -> None:
    article = complete_result().article
    assert article is not None
    snapshot = EvidenceSnapshot(
        snapshot_id="a" * 64,
        captured_at="2026-07-15T00:00:00+00:00",
        input_url="https://example.com/story",
        canonical_url="https://example.com/canonical-story",
        provider="direct",
        article=article,
        attempts=[Attempt(provider="direct", status="success", http_status=200)],
    )

    assert EvidenceSnapshot.from_dict(snapshot.to_dict()) == snapshot
    assert snapshot.to_dict()["schema_version"] == 1
    assert snapshot.to_dict()["access_mode"] == "public"


def test_deduplicated_snapshot_permissions_are_repaired(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")
    snapshot = archive.store(complete_result())
    assert snapshot is not None
    destination = archive.snapshots_dir / f"{snapshot.snapshot_id}.json"
    destination.chmod(0o644)

    archived_again = archive.store(complete_result())

    assert archived_again is not None
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600


def test_evidence_archive_stores_private_content_addressed_snapshot(tmp_path: Path) -> None:
    archive = EvidenceArchive(tmp_path, now=lambda: "2026-07-15T00:00:00+00:00")

    snapshot = archive.store(complete_result())

    path = tmp_path / "snapshots" / f"{snapshot.snapshot_id}.json"
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "snapshots").stat().st_mode) == 0o700
    assert json.loads(path.read_text()) == snapshot.to_dict()
    assert archive.store(complete_result()).snapshot_id == snapshot.snapshot_id
