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

For the optional authenticated Chrome provider:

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

### Explain provider decisions

```bash
articlex URL --explain
```

### Privacy-sensitive mode

```bash
articlex URL --no-third-party
```

This restricts retrieval to the publisher and an existing local authenticated-browser profile. By default, failed direct retrieval can disclose the requested URL to Jina Reader, the RemovePaywalls-selected proxy, Wayback, and Archive.today.

### Best partial body

```bash
articlex URL --allow-partial
```

This is opt-in. Default behavior is fail-closed: full article or no article.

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
$ARTICLEX_HOME/browser-profile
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

Set file permissions to `0600`. An `ARTICLEX_COOKIE` environment variable is also supported for secret-manager injection, but do not place raw cookies in shell history, source code, logs, or issue reports.

Publisher cookies are sent only to the original publisher host. A raw Cookie header is removed before any cross-origin redirect and is never sent to Jina, AccessArticleNow, Wayback, or Archive.today.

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

The first candidate that passes completeness validation wins. Provider failures are isolated and recorded.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | A complete article was returned, or partial output was explicitly allowed |
| `2` | No complete representation was found |
| `3` | Invalid or unsafe URL |
| `4` | Local configuration or retrieval setup error |

## Security model

- Only `http` and `https` URLs are accepted.
- URL credentials, localhost, private, loopback, link-local, multicast, and other non-public addresses are rejected.
- Every redirect target is revalidated.
- Responses are capped at 10 MB and redirects at five hops.
- Network retries are bounded.
- Complete-result cache files are created with mode `0600`.
- Cookie values are never included in result JSON or provider diagnostics.
- Tests contain only synthetic article fixtures; no publisher article body is committed.

See [SECURITY.md](SECURITY.md) and [docs/architecture.md](docs/architecture.md).

## Current FT acceptance evidence

The exact supplied FT URL is an opt-in live test:

```bash
ARTICLEX_RUN_LIVE=1 uv run pytest tests/live/test_ft_live.py -q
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
