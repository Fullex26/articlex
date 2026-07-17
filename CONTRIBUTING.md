# Contributing to articlex

Thanks for considering a contribution to articlex. We welcome bug reports, feature ideas, documentation improvements, and code contributions that make the CLI more reliable, safe, and useful.

## Before you begin

- Read the [README](README.md) and [security model](SECURITY.md).
- Search existing issues and pull requests before opening a new one.
- Keep changes focused; please discuss substantial changes in an issue first.

## Reporting bugs

Open a GitHub issue with:

- a clear, descriptive title;
- articlex version, Python version, and operating system;
- exact commands, expected behavior, and actual behavior;
- a minimal reproducible example and any relevant sanitized output.

Do not include cookies, credentials, private URLs, or copyrighted article content in an issue.

## Suggesting features

Open an issue describing the problem, your proposed solution, and any alternatives considered. Explain who benefits and how the change fits articlex's safety and privacy goals.

## Development setup

articlex requires Python 3.11+ and uses [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/Fullex26/articlex.git
cd articlex
uv sync --all-extras
```

## Coding standards and checks

Write clear, typed Python that follows the existing project structure and keeps behavior covered by tests. Before submitting a pull request, run:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

Add or update tests for behavior changes. Tests must be deterministic and must not require real credentials, private data, or live publisher content.

## Branches and pull requests

`main` contains stable releases. `dev` is the integration branch.

1. Fork the repository and create a focused branch from `dev`, for example `fix/cache-timeout` or `feat/json-output`.
2. Make the change, add tests and documentation where appropriate, and run the checks above.
3. Use an imperative, scoped commit message, such as `fix: reject invalid redirect target` or `docs: clarify cookie-file setup`.
4. Open a pull request targeting `dev`—not `main`—with a concise summary, rationale, tests run, and linked issue where applicable.
5. Respond to review feedback and keep the branch current with `dev`. Maintainers promote reviewed integration changes from `dev` to `main` for releases.

Please avoid unrelated refactors, generated files, and changes that weaken the project's security, privacy, or legitimate-access boundaries.

## Code of conduct

Be respectful, constructive, and collaborative. We value thoughtful contributions from people of all experience levels.
