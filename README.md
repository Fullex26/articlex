# articlex

`articlex` is an agent-native CLI that resolves an article URL, extracts the best complete representation it can legitimately access, and prints clean Markdown or structured JSON.

```bash
articlex "https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a"
```

The bare-URL invocation is the primary interface. Successful Markdown output contains only the article. Diagnostics go to stderr; JSON mode includes provenance and every provider attempt.

## What “complete” means

`articlex` keeps retrieval and extraction separate and refuses to label these as full articles:

- subscription or sign-in shells;
- Cloudflare/security-verification pages;
- Archive.today CAPTCHA pages;
- navigation-heavy pages without an article body;
- bodies below the configurable word threshold.

If no complete representation exists, it exits with code `2` and prints nothing to Markdown stdout. It does **not** automate CAPTCHA solving, steal sessions, defeat hard server-side authentication, or claim universal paywall removal.

## Install

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Fullex26/articlex.git
cd articlex
uv sync
uv run articlex --help
```

Install as a standalone tool from a checkout:

```bash
uv tool install .
articlex --version
```

Install an immutable public release directly from GitHub:

```bash
uv tool install 'git+https://github.com/Fullex26/articlex.git@v0.1.4'
```

See [CHANGELOG.md](CHANGELOG.md) for release notes. GitHub Releases contain the wheel,
source distribution, SHA-256 checksums, and build provenance.

For the optional authenticated Chrome provider (requires Google Chrome installed locally):

```bash
uv tool install '.[browser]'
```

## Use

### Markdown

```bash
articlex "https://www.paulgraham.com/greatwork.html"
```

### JSON

```bash
articlex URL --json
```

Key fields:

```json
{
  "ok": true,
  "input_url": "https://publisher.example/story",
  "provider": "direct",
  "article": {
    "title": "Story title",
    "markdown": "# Story title\n\n...",
    "canonical_url": "https://publisher.example/story",
    "word_count": 842,
    "completeness": "full",
    "warnings": []
  },
  "attempts": [
    {
      "provider": "direct",
      "status": "success",
      "http_status": 200,
      "word_count": 842,
      "completeness": "full"
    }
  ],
  "error": null,
  "cached": false
}
```

### stdin

```bash
printf '%s\n' 'https://example.com/story' | articlex
```

### Agent batch (JSONL)

For an agent's final, bounded shortlist, pass one canonical URL per line and receive one stable JSON result per input line:

```bash
printf '%s\n' \
  'https://www.paulgraham.com/greatwork.html' \
  'https://example.com/unavailable' \
  | articlex batch --jsonl --no-third-party --timeout 20
```

`articlex batch` is deliberately **not** a crawler or discovery system. It resolves at most 20 URLs by default, processes them sequentially, follows no links, and preserves input order. Exact duplicate URL lines are resolved once and replayed in their original positions. Individual failures are result records; they do not abort the remaining shortlist.

```text
exit 0: valid batch invocation completed; inspect each JSONL object's `ok` / `error`
exit 4: invalid batch invocation, unreadable input, or input exceeds `--max-items`
```

Use a file instead of stdin when convenient:

```bash
articlex batch --jsonl --input final-shortlist.txt --max-items 10 --no-third-party
```

All regular policy flags apply per URL: `--no-cache`, `--no-evidence-archive`, `--no-third-party`, `--cookie-file`, `--provider`, `--timeout`, and `--min-words`.

### Search

Search the web and your locally resolved articles from the CLI:

```bash
articlex search "query"
```

By default, `articlex search` combines two providers:

- **Serper** — Google search results via Serper; set `SERPER_API_KEY` to enable it.
- **Local FTS5 index** — full-text search over articles previously resolved by `articlex`, stored locally at `$ARTICLEX_HOME/search/search.db`.

Useful search flags:

```bash
articlex search "query" --json
articlex search "query" --limit 5
articlex search "query" --providers local,serper
articlex search "query" --no-local
articlex search "query" --resolve --timeout 20 --no-third-party
```

`--json` prints structured results, `--limit` sets the maximum number of results, and `--providers` selects a comma-separated provider list. `--no-local` skips the local FTS5 index. `--resolve` resolves each search-result URL to a complete article when possible; `--timeout` and `--no-third-party` apply to those resolutions. Successful normal URL resolutions automatically populate the local index unless `--no-cache` or `--no-evidence-archive` is used, and successful `search --resolve` results are indexed too when the local index is enabled.

Provider order controls cross-provider ranking because local FTS5, Serper, and Brave use different native score scales. Within each provider, its native order is preserved. User queries are treated as plain text rather than raw FTS5 syntax.

When every selected provider fails, or when a provider name or numeric argument is invalid, search exits `4` rather than pretending the result set is empty. JSON mode returns an error object with `ok: false`; a valid empty search remains `[]` with exit `0`.

### Explain provider decisions

```bash
articlex URL --explain
```

### Privacy-sensitive mode

```bash
articlex URL --no-third-party
```

This restricts retrieval to the publisher and an existing local authenticated-browser profile. By default, failed direct retrieval can disclose the requested URL to Jina Reader, the RemovePaywalls-selected proxy, Wayback, and Archive.today.

### Private evidence archive

By default, Articlex checks a local, private evidence archive before any network retrieval. Every successful **directly fetched public** full resolution is stored as an immutable, content-addressed JSON snapshot under:

```text
$ARTICLEX_HOME/evidence/
```

A snapshot preserves the original and canonical URL, selected provider, provider attempts, capture timestamp, extracted Markdown, and completeness metadata. It is a local evidence cache for material already legitimately accessible—not a public service, paywall bypass, anti-bot workaround, or substitute for publisher access.

Cookie-authenticated and browser-authenticated retrievals never read from or write to this archive in v1. Use a fresh network path when required:

```bash
articlex URL --no-evidence-archive
```

### Best partial body

```bash
articlex URL --allow-partial
```

This is opt-in. Default behavior is fail-closed: full article or no article. When partial output is explicitly allowed, the CLI exits `0`; JSON reports `ok: true` while preserving `article.completeness: "partial"`, and Markdown mode writes a warning to stderr.

## Publisher subscriptions

A publisher subscription is the most reliable and cleanest path for hard server-side paywalls. `articlex` supports two local-only methods.

### One-time Chrome profile setup

Install the browser extra, then run:

```bash
export ARTICLEX_HOME=/Volumes/ClawData/articlex-data
articlex auth ft
```

A local Chrome window opens. Sign in on the Financial Times page yourself, then return to the terminal and press Enter. `articlex` stores the Chrome profile locally under:

```text
$ARTICLEX_HOME/browser-profiles/ft
```

Subsequent bare-URL runs automatically try that profile after direct retrieval and before third-party services:

```bash
articlex "https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a"
```

Credentials are entered only into the publisher page. `articlex` does not receive or store the password itself.

### Cookie file

For agents or CI, provide a Netscape-format cookie file through a protected environment variable:

```bash
ARTICLEX_COOKIE_FILE=/secure/path/ft.cookies articlex URL
```

Set file permissions to `0600`. Raw Cookie-header environment variables are intentionally unsupported because an unscoped secret could be sent to an attacker-controlled input host.

Cookie-file entries retain their Netscape domain, path, expiry, and `Secure` attributes. Explicit cookie paths are validated before cache lookup. Anonymous full results may be cached; cookie- and browser-authenticated retrievals bypass cache entirely so content cannot cross account contexts. Authenticated publisher retrieval uses a dedicated HTTP client; Jina, AccessArticleNow, Wayback, and Archive.today use a separate cookie-free client.

## Provider order

1. Seven-day local cache of previously validated complete results
2. Direct publisher HTTP, optionally with publisher-scoped cookies
3. Existing local authenticated Chrome profile
4. Jina Reader
5. Current RemovePaywalls-selected proxy:
   - FT: `ft.accessarticlenow.com`
   - other publishers: `periscope.corsfix.com`
6. Wayback Machine
7. Archive.today latest Memento

Provider order is canonical even when `--provider` filters are supplied. Expected provider/Articlex failures are isolated and recorded; unexpected programming defects propagate through the Python API and are converted to `INTERNAL_ERROR` only at the CLI boundary.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | A complete article was returned, or partial output was explicitly allowed |
| `2` | No complete representation was found |
| `3` | Invalid or unsafe URL |
| `4` | Local configuration, setup, argument, or unexpected internal error |

### Python API failure contract

`resolve_url()` returns a failed `ResolveResult` for ordinary resolution outcomes such as no complete representation or an unavailable requested provider. It raises `InvalidURLError` for unsafe URLs and `ConfigurationError` for invalid numeric configuration. Expected provider `ArticlexError` failures are recorded as attempts; unexpected programming errors propagate to API callers. The CLI catches those unexpected errors at its outer boundary and emits `INTERNAL_ERROR` with exit `4` without exposing exception details in JSON.

## Security model

- Only `http` and `https` URLs are accepted.
- URL credentials, localhost, private, loopback, link-local, multicast, and other non-public addresses are rejected.
- Every redirect target is revalidated and direct HTTP connections are pinned to validated public addresses.
- Authenticated browser navigation is pinned to the validated article hostname; cross-host HTTP(S) subresources are blocked.
- Only complete `200 OK` responses are eligible; `206 Partial Content` and other statuses cannot become full articles.
- Responses are capped at 10 MB and redirects at five hops.
- Network retries are bounded.
- Complete-result cache files are created with mode `0600`.
- Local search directories are restricted to mode `0700`; the SQLite database and sidecar files use mode `0600`.
- Cookie values are never included in result JSON or provider diagnostics.
- Tests contain only synthetic article fixtures; no publisher article body is committed.

See [SECURITY.md](SECURITY.md) and [docs/architecture.md](docs/architecture.md).

## Current FT acceptance evidence

The exact supplied FT URL is an opt-in live test:

Run the unauthenticated fail-closed contract:

```bash
ARTICLEX_RUN_LIVE=1 uv run pytest tests/live/test_ft_live.py::test_target_ft_article_fails_closed_without_authentication -q
```

Run authenticated success only with a legitimate local FT profile:

```bash
ARTICLEX_RUN_FT_AUTH=1 uv run pytest tests/live/test_ft_live.py::test_target_ft_article_is_complete_with_authenticated_session -q
```

As tested on 2026-07-14 **without an authenticated FT session**:

- FT direct: Cloudflare/security block;
- Jina: subscription shell;
- RemovePaywalls FT proxy: subscription shell;
- Wayback: no complete snapshot;
- Archive.today: CAPTCHA/HTTP 429.

`articlex` therefore correctly returns `NO_COMPLETE_REPRESENTATION` rather than mislabelling the shell. Complete FT retrieval requires a valid local FT session, an accessible public snapshot, or a provider that lawfully returns the body. See [docs/live-acceptance.md](docs/live-acceptance.md).

## Development

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python3 -m build --outdir .artifacts
```

Live network tests are skipped unless explicitly enabled.

## License

MIT
