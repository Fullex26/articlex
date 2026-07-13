# Live FT acceptance gate

## Target

```text
https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a
```

Expected title prefix:

```text
Dubai plans new port
```

## Two live contracts

### Unauthenticated fail-closed

```bash
ARTICLEX_RUN_LIVE=1 uv run pytest \
  tests/live/test_ft_live.py::test_target_ft_article_fails_closed_without_authentication -q
```

This must exit successfully only when Articlex returns `NO_COMPLETE_REPRESENTATION` without labelling any candidate full.

### Authenticated success

Pass criteria:

- CLI exit code `0`;
- `ok: true`;
- title contains the expected prefix;
- completeness is `full`;
- at least 250 extracted body words;
- no subscription-wall, bot-challenge, or CAPTCHA markers;
- selected provider and all prior attempts appear in JSON provenance.

## Authenticated command

```bash
ARTICLEX_RUN_FT_AUTH=1 uv run pytest \
  tests/live/test_ft_live.py::test_target_ft_article_is_complete_with_authenticated_session -q
```

Direct CLI evidence:

```bash
articlex 'https://www.ft.com/content/1f97b548-1bd8-41c8-8380-043ec688d77a' \
  --json --no-cache --timeout 25
```

## Unauthenticated result on 2026-07-14

The acceptance gate did not pass from the build environment:

| Provider | Result |
|---|---|
| Direct FT | security block / incomplete body |
| Jina Reader | detected subscription shell |
| RemovePaywalls-selected FT proxy | detected subscription shell |
| Wayback | no complete usable snapshot |
| Archive.today | CAPTCHA / HTTP 429 |

Expected failure contract:

```json
{
  "ok": false,
  "error": {
    "code": "NO_COMPLETE_REPRESENTATION",
    "message": "No complete accessible representation was found"
  }
}
```

The CLI exits `2`; it does not print a teaser as a full article.

## Authenticated rerun

Install browser support and create a local subscription session:

```bash
export ARTICLEX_HOME=/Volumes/ClawData/articlex-data
uv sync --extra browser
uv run articlex auth ft
ARTICLEX_RUN_FT_AUTH=1 uv run pytest \
  tests/live/test_ft_live.py::test_target_ft_article_is_complete_with_authenticated_session -q
```

The sign-in is performed by the user in the FT page. Do not put credentials in repository files, terminal arguments, tests, logs, or chat.
