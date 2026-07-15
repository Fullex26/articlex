# Private Evidence Archive Implementation Plan

> **For Hermes:** Use strict TDD for every production behavior in this plan.

**Goal:** Add a local-first, content-addressed Articlex evidence archive that preserves complete publicly/authorised accessible article representations with provenance and lets future URL resolutions reuse them before network retrieval.

**Architecture:** Add a standalone `EvidenceArchive` storage module beneath `$ARTICLEX_HOME/evidence/`. Immutable snapshot files are content-addressed **capture receipts**: their SHA-256 preimage is canonical UTF-8 JSON of every immutable receipt field except `snapshot_id` (schema, timestamp, URLs, provider, access/retention decision, article, and attempts). A mutable, private URL index maps canonical URLs to ordered receipt IDs. The resolver service reads the archive before network providers only when the archive hit is compatible with the invocation policy, and archives a successful eligible result afterward. v1 has an explicit allowlist: direct-provider, unauthenticated, full results only. Any authenticated cookie/browser, proxy, reader, archive, or other third-party retention is out of scope.

**Tech Stack:** Python 3.11+, stdlib JSON/hashlib/pathlib, existing dataclasses, pytest, Ruff, strict Mypy.

## Policy and non-goals

- Store only direct-provider representations resolved without browser or cookie authentication, subject to an explicit `RetentionEligibility` decision persisted with each receipt.
- The v1 retention allowlist excludes every third-party transform, proxy, reader, archive, browser, and cookie-backed result; it does not claim robots enforcement, which is a separate retrieval-policy capability.
- Archive reads must respect the invocation's `min_words`, provider filter, third-party posture, and archive opt-out; an archive hit preserves the original producing provider and reports a synthetic current `evidence-archive/cache_hit` attempt.
- Do not bypass paywalls, anti-bot controls, CAPTCHAs, publisher authentication, or rate limits.
- Do not expose a public server/API. Storage remains local under `$ARTICLEX_HOME`.
- Do not make briefing agents depend on archive success in this change.
- Preserve original URL, canonical URL, selected provider, provider attempts, timestamp, extracted Markdown, completeness, access classification, retention reason/policy version, and schema version.
- Snapshot files are append-only and private (`0600`); archive directories are private (`0700`). Corrupt indexes are treated as misses and not overwritten during normal operation.
- Archive retention is default-on for eligible public direct results at the user's request. Delete `$ARTICLEX_HOME/evidence/` to erase all retained snapshots. The archive must remain outside Git and has no network listener.

---

### Task 1: Define immutable evidence snapshot models

**Files:**
- Modify: `src/articlex/models.py`
- Test: `tests/test_evidence.py`

1. Write a failing test for `EvidenceSnapshot` JSON round-trip and deterministic snapshot identity input.
2. Add `EvidenceSnapshot` with schema version, snapshot ID, capture time, input/canonical URL, selected provider, article, and attempts.
3. Verify the targeted test passes.

### Task 2: Implement private immutable snapshot storage

**Files:**
- Create: `src/articlex/evidence.py`
- Test: `tests/test_evidence.py`

1. Write failing tests that a complete result stores an immutable snapshot and private file permissions.
2. Implement content-addressed snapshot IDs derived from canonical URL, provider, and exact Markdown.
3. Write a snapshot atomically only when its content-addressed file does not already exist.
4. Verify targeted tests pass.

### Task 3: Implement URL index and archive lookup

**Files:**
- Modify: `src/articlex/evidence.py`
- Test: `tests/test_evidence.py`

1. Write failing tests for lookup by original/canonical URL, latest snapshot selection, and corrupted-index fail-closed behavior.
2. Implement a mutable `urls/<hash>.json` index with ordered snapshot IDs.
3. Ensure unknown/corrupt/partial snapshots are never returned as successful results.
4. Verify targeted tests pass.

### Task 4: Wire anonymous Articlex resolutions to the archive

**Files:**
- Modify: `src/articlex/service.py`
- Test: `tests/test_service.py`

1. Write failing tests that an archive hit avoids fetcher/provider construction and returns `cached=True` with provider `evidence-archive` provenance.
2. Write failing tests that successful anonymous network resolutions are archived.
3. Write failing tests that cookie/browser access modes neither read nor write the evidence archive.
4. Implement archive lookup before ordinary cache/network retrieval, then archive store after an anonymous full result.
5. Verify service tests and full suite pass.

### Task 5: Add agent-safe CLI controls and documentation

**Files:**
- Modify: `src/articlex/cli.py`, `README.md`, `SECURITY.md`, `docs/architecture.md`
- Test: `tests/test_cli.py`

1. Write failing CLI tests for `--no-evidence-archive` and stable JSON provenance on archive hits.
2. Add a per-invocation archive opt-out, preserving stdout/stderr and JSON contracts.
3. Document public-only v1 retention, storage location, immutable/provenance behavior, and non-goals.
4. Verify targeted and full tests pass.

### Task 6: Release verification

**Files:** none beyond any test fixes

1. Run `uv run pytest -q`.
2. Run Ruff check and format check.
3. Run strict Mypy, `uv lock --check`, dependency audit, `git diff --check`.
4. Build wheel/sdist and test installed wheel version.
5. Run public live smoke through the new archive twice: first network resolution creates a snapshot; second run succeeds with the network disabled or a recording fetcher proving archive reuse.
6. Request independent read-only review before opening a PR.
