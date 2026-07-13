# articlex MVP implementation plan

> **Historical implementation record:** The shipped CLI uses argparse/dataclasses, `--json`, and versioned private JSON cache files. These supersede the preliminary Typer/Pydantic/SQLite and `--format json` notes below.

> **For Phanessa:** Execute this plan with strict vertical TDD and verify the supplied FT URL end to end.

**Goal:** Build an agent-native CLI where `articlex <URL>` emits the complete accessible article as Markdown and `--format json` emits a stable machine contract.

**Architecture:** Normalize and validate the URL, then run ordered provider adapters (direct, Periscope, AccessArticleNow, public archives). Extract each returned representation with Trafilatura, reject shells/truncations using deterministic completeness checks, and return the highest-quality candidate with provenance. Cache only normalized results locally.

**Tech stack:** Python 3.11+, Typer, HTTPX, Trafilatura, Pydantic, platformdirs, pytest, Ruff, mypy, uv.

## Acceptance criteria

1. `articlex https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a` exits 0 and writes the full article Markdown to stdout.
2. `articlex URL --format json` returns title, author/date when available, canonical/resolved URLs, provider, content, word count, confidence/completeness, and attempt provenance.
3. Invalid/private-network URLs fail closed before network access.
4. Provider failures fall through without polluting stdout; all diagnostics use stderr.
5. A selected candidate must pass deterministic title/body/paragraph/paywall-shell checks.
6. Tests do not commit full copyrighted article text; live acceptance asserts metadata, minimum length, structural completeness, and absence of paywall markers.

## Vertical tasks

1. **CLI contract:** Write a failing CLI test for URL-in/Markdown-out and safe JSON errors; implement minimal command and models.
2. **URL safety:** Write failing tests for normalization, tracking removal, invalid schemes, credentials, localhost/private hosts, and redirect validation; implement URL policy.
3. **Extraction:** Write failing fixture tests for full article versus teaser/paywall shell; implement Trafilatura extraction and candidate scoring.
4. **Providers:** Write failing adapter tests using HTTPX mock transports; implement direct, Periscope, AccessArticleNow, and Archive.today resolution.
5. **Orchestration:** Write failing tests for ordered fallback, attempt ledger, timeout/rate-limit handling, and selection; implement resolver.
6. **Cache:** Write failing tests for content-addressed SQLite caching and privacy-safe keys; implement cache.
7. **Live acceptance:** Run the supplied FT URL through the installed CLI; require a full candidate and verify clean Markdown/JSON.
8. **Quality gates:** Run pytest, Ruff, mypy, build, dependency audit, security review, install smoke test, and GitHub Actions.
9. **Publish:** Commit, push to the private GitHub repo, verify remote contents and CI, and document known constraints.
