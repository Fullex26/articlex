# Architecture

## Goal

Given one public HTTP(S) article URL, return the first complete accessible representation as clean Markdown or JSON with provider provenance.

## Flow

```text
CLI (single URL or bounded JSONL batch)
  -> URL normalization and SSRF validation
  -> private evidence archive (directly fetched public snapshots)
  -> complete-result cache
  -> ordered provider adapters
  -> bounded HTTP/browser retrieval
  -> Trafilatura or reader-Markdown extraction
  -> completeness validation
  -> Markdown / JSON / exit code
```

## Components

| Module | Responsibility |
|---|---|
| `urls.py` | Normalize URLs without changing query semantics; reject unsafe destinations |
| `fetch.py` | Manual redirects, validated-IP connection pinning, bounded retries/body size, cookie isolation |
| `providers.py` | Direct, browser, Jina, RemovePaywalls proxy, Wayback, Archive.today adapters |
| `extract.py` | HTML/Markdown extraction, metadata, challenge/paywall detection, word threshold |
| `resolver.py` | Isolate expected provider errors, select first full result, retain best partial diagnostics |
| `evidence.py` | Local immutable, content-addressed snapshots of directly fetched public complete results |
| `batch.py` | Bounded sequential JSONL batch parsing, policy forwarding, duplicate memoization, and per-item failure isolation |
| `cache.py` | Private, policy-aware local cache of anonymous complete results only |
| `service.py` | Application wiring and provider policy |
| `cli.py` | Stable stdout/stderr, JSON contract, exit codes, stdin |
| `auth.py` | User-controlled local Chrome profile setup |

## Provider contract

Each provider returns:

- the original request URL;
- its provider name;
- retrieval URL and final URL;
- HTTP status and duration when available;
- an extracted article candidate;
- attempt status, completeness, word count, and bounded error text.

Provider exceptions are isolated so one failed dependency does not abort the pipeline.

## Completeness gate

A candidate is `blocked` when known security-verification or subscription-wall markers appear. It is `partial` when a body exists but is below `--min-words`. Only a `full` candidate is returned by default.

This is deliberately precision-first. The live test should optimize for not falsely claiming `full`, rather than maximizing the amount of text returned.

## Evidence archive boundary

The evidence archive is local-only and never serves a network API. It stores only complete direct-provider results obtained without cookie or browser authentication; third-party reader/proxy results are deliberately excluded. Snapshot payloads are immutable/content-addressed; URL indexes are private mutable pointers to the latest valid snapshot. A corrupt index or snapshot fails closed and resolution continues through the normal pipeline. `--no-evidence-archive` bypasses both reading and writing this layer.

## Authentication boundary

Publisher credentials are not provider inputs. The supported authenticated paths are:

1. domain-scoped cookies on the direct publisher request; or
2. a local persistent Chrome profile controlled by the user.

The authenticated browser is enabled only for an explicit publisher-domain profile (`browser-profiles/ft` for `ft.com`). It pins Chromium DNS for the exact validated article hostname, blocks cross-host HTTP(S) requests, rejects non-public destinations, and prevents navigation outside that host. This deliberately trades some third-party page assets for a closed network boundary. Raw Cookie-header configuration is unsupported; domain-scoped cookie files are never loaded into third-party provider clients.

## Extension points

Add a provider by implementing:

```python
class Provider(Protocol):
    name: str
    def retrieve(self, url: str) -> ProviderResult: ...
```

Add domain-specific policies in provider construction rather than UI code. Keep extraction and completeness rules provider-independent.
