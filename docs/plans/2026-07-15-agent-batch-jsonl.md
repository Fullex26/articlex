# Agent Batch JSONL Plan

> **For Hermes:** Build each behavior using RED → GREEN → REFACTOR.

## Goal

Make Articlex directly useful to autonomous collection agents without turning it into a crawler or discovery engine. An agent supplies a bounded list of canonical URLs; Articlex returns one stable JSON result per item, preserving input order and isolating failures.

## Scope

Add `articlex batch`:

```bash
printf '%s\n' URL_A URL_B | articlex batch --jsonl --no-third-party
```

- Input: one URL per non-empty stdin line, or one URL per line in `--input FILE`.
- Output: one `ResolveResult` JSON object per accepted input line on stdout, in input order.
- Each URL is resolved through the same `resolve_url()` policy as the existing one-URL CLI.
- Invalid/unsafe URLs and ordinary resolution failures are emitted as their normal stable result envelope; they do not terminate the batch.
- `--max-items` defaults to 20 and rejects larger inputs before any network work.
- Duplicate exact input URLs are resolved once and replayed as the same result for later lines, while retaining ordered one-line-per-input output.
- All batch controls preserve the existing per-resolution policy flags: timeout, min-words, cache/evidence archive, third-party posture, cookie file, and provider filter.

## Non-goals

- No URL discovery, crawling, link-following, queueing, scheduling, daemon, HTTP API, cloud storage, proxy rotation, or access-control bypass.
- No parallel request execution in v1. Sequential operation is intentional: it limits per-domain pressure and makes retries/circuit behavior explicit in a later policy layer.
- No changes to scheduled Daily or Afternoon Brief jobs.

## Contract

- `articlex batch --jsonl` requires `--jsonl`; there is no human/Markdown batch mode.
- stdout is JSONL only: exactly one JSON object per accepted input line, no progress text.
- diagnostics and invocation-level errors go to stderr.
- Invocation-level invalid configuration/input returns exit `4` and emits no partial batch stream.
- After valid input begins processing, exit `0` even if individual results are `NO_COMPLETE_REPRESENTATION`, `INVALID_URL`, or `INTERNAL_ERROR`; the agent reads each result's `ok`/`error` field.
- The batch uses an in-memory exact-URL memo only; it does not override normal Articlex cache or evidence policy.

## Implementation tasks

### 1. Batch request parsing

**Files:** `src/articlex/batch.py`, `tests/test_batch.py`

Write failing tests for reading stdin/file lines, blank-line removal, max-items validation, and duplicate preservation. Implement a small pure parser with no network calls.

### 2. Ordered resolution runner

**Files:** `src/articlex/batch.py`, `tests/test_batch.py`

Write failing tests for input-order results, per-item exception conversion to stable `ResolveResult`, exact duplicate memoization, and forwarding policy kwargs. Implement a sequential `resolve_batch()` runner.

### 3. CLI command boundary

**Files:** `src/articlex/cli.py`, `tests/test_cli.py`

Write failing tests for `batch --jsonl`, JSONL-only stdout, standard policy flag forwarding, malformed invocation behavior, and exit semantics. Add a dedicated batch parser before the normal one-URL parser.

### 4. Docs and briefing contract

**Files:** `README.md`, `docs/briefing-integration.md`, `docs/architecture.md`

Document bounded agent batch behavior, individual-result handling, no-crawler boundary, and shadow-mode use. Do not modify crons.

### 5. Verification

Run full pytest, Ruff, format, Mypy, lock check, audit, build/Twine/wheel smoke, public batch smoke with only public URLs, and an independent review before PR.

## Acceptance criteria

1. An agent can pass a final shortlist as JSONL/lines and receive exactly one machine-readable result per input line.
2. One bad URL or transient internal failure cannot prevent remaining URLs from being processed.
3. The batch never performs more than its default bounded item count or duplicates direct work for exact duplicate URLs.
4. Existing single-URL CLI and JSON contracts remain unchanged.
5. The feature does not expand Articlex into a discovery, crawling, or bypass tool.
6. Scheduled brief jobs remain unchanged.
