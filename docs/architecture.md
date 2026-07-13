# Architecture

## Goal

Given one public HTTP(S) article URL, return the first complete accessible representation as clean Markdown or JSON with provider provenance.

## Flow

```text
CLI
  -> URL normalization and SSRF validation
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
| `urls.py` | Normalize URLs, remove common tracking parameters, reject unsafe destinations |
| `fetch.py` | Manual redirects, bounded retries/body size, cookie isolation |
| `providers.py` | Direct, browser, Jina, RemovePaywalls proxy, Wayback, Archive.today adapters |
| `extract.py` | HTML/Markdown extraction, metadata, challenge/paywall detection, word threshold |
| `resolver.py` | Provider isolation, first-full selection, best-partial diagnostics |
| `cache.py` | Private local cache of complete results only |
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

## Authentication boundary

Publisher credentials are not provider inputs. The supported authenticated paths are:

1. domain-scoped cookies on the direct publisher request; or
2. a local persistent Chrome profile controlled by the user.

The authenticated browser runs before URL-disclosing third-party providers. Raw Cookie headers are never forwarded cross-origin.

## Extension points

Add a provider by implementing:

```python
class Provider(Protocol):
    name: str
    def retrieve(self, url: str) -> ProviderResult: ...
```

Add domain-specific policies in provider construction rather than UI code. Keep extraction and completeness rules provider-independent.
