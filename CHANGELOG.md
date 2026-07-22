# Changelog

All notable changes to Articlex are documented here.

## 0.1.4 — 2026-07-21

- Make local FTS5 indexing idempotent by URL and migrate away pre-existing duplicates.
- Treat local search input as plain text instead of raw FTS5 syntax.
- Preserve configured provider order across incomparable provider score scales.
- Return nonzero, machine-readable failures for invalid providers, invalid limits, and total provider failure.
- Add `--timeout` and `--no-third-party` controls to `search --resolve`.
- Restrict local search directories to `0700` and SQLite files to `0600`.
- Respect `--no-evidence-archive` when deciding whether to populate the local search index.

## 0.1.3 — 2026-07-21

- Add Serper, Brave, and local SQLite FTS5 search.
- Automatically index successfully resolved articles.

## 0.1.2 — 2026-07-20

- Add bounded JSONL batch resolution and the private evidence archive.
