# Briefing Integration Contract

## Purpose

Articlex is a non-blocking evidence-enrichment step for a final shortlist of canonical article URLs. It does not perform story discovery and it must not determine whether a briefing is delivered.

## Agent flow

```text
Discovery → candidate ranking → original source URL → Articlex → evidence-backed summary
```

1. Preserve the original publisher URL and source attribution from discovery.
2. Call Articlex only after a story is already a serious editorial candidate.
3. Prefer one invocation per final candidate, with bounded timeouts.
4. Use Articlex JSON output as evidence only when `ok` is `true` and `article.completeness` is `full`.
5. Keep the original direct publisher URL in the published briefing even if Articlex uses a different permissible representation.

## Default command

For one high-priority candidate:

```bash
articlex "$URL" --json --timeout 20 --no-third-party
```

For a final shortlist, use the bounded JSONL batch interface:

```bash
printf '%s\n' "$URL_1" "$URL_2" \
  | articlex batch --jsonl --max-items 10 --timeout 20 --no-third-party
```

`--no-third-party` is the default briefing posture for premium or sensitive URLs. It prevents the URL from being disclosed to reader and archive services. Batch processes sequentially, follows no links, and emits one result per candidate; it is not a crawler.

## Evidence archive behavior

For direct public complete pages, Articlex automatically stores a local immutable snapshot under `$ARTICLEX_HOME/evidence` and checks it before network retrieval on subsequent runs.

The archive stores only direct public results. Cookie-authenticated, browser-authenticated, Jina, proxy, and other third-party results are excluded. Use `--no-evidence-archive` when the agent explicitly needs a fresh resolution.

## Failure handling

- Exit `0`, `ok: true`, `completeness: full`: summary may rely on Articlex content.
- Exit `2`, `NO_COMPLETE_REPRESENTATION`: keep the candidate only if another readable primary/visible/syndicated source supports the claim; otherwise drop it.
- Exit `3` or `4`: record the failure internally, do not repeat blind retries, and continue briefing collection.
- Articlex failure must never reduce the required briefing story count, block market collection, or block delivery.

## Prohibited behavior

- Do not treat a paywall shell, lead paragraph, search snippet, or partial body as verified full evidence.
- Do not alter source attribution to the Articlex provider.
- Do not route subscriber cookies or browser sessions to a third party.
- Do not call Articlex on every discovered URL; use a bounded shortlist and per-domain budget.
- Do not use Articlex to defeat access controls, CAPTCHA, rate limits, or anti-bot systems.

## Rollout

1. Install the current Articlex wheel into the scheduler runtime.
2. Run in shadow mode for five briefing cycles: store Articlex results and compare summaries without changing published copy.
3. Measure full-result rate, archive-hit rate, latency, evidence failures, and source-domain integrity.
4. Enable Articlex only for the final 5–10 daily candidates and 10–15 afternoon candidates if the shadow gate passes.
5. Preserve current browser/primary-source fallbacks throughout.
