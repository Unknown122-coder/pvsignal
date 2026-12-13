# pvsignal pipeline

The batch pipeline described in `../docs/04-architecture.md`.

```
uv sync
uv run pvsignal --version
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
```

Data is written under `../data/` (gitignored).
