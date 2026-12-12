# Contributing

Thanks for helping. Issues and pull requests are welcome.

1. `uv sync --group dev`
2. Make the change; add or update a test (`tests/unit`, `tests/tools` with the fake API, `tests/contract`).
3. `uv run black . && uv run ruff check . && uv run pytest`
4. Open a pull request describing what changes for users.

The tool rules (naming, flat schemas, errors with a next step) are at the top of `mcmeta/tools/_registry.py`. Never include real tokens, client
secrets or personal Page or account data in code, tests or issues.
