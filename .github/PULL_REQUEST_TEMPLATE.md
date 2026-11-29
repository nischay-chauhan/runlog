## What changed

<!-- A short description of the change. -->

## Why

<!-- The problem this solves, or the issue it closes. -->

Closes #

## How I tested it

<!-- Commands, new tests, and any manual checks. -->

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

## Checklist

- [ ] Tests cover the new behavior and its failure path.
- [ ] Public API or CLI changes are documented.
- [ ] Cassette changes are intentional and the JSON diff is included.
- [ ] No secrets, tokens, or real customer data are committed.
- [ ] I have read `CONTRIBUTING.md`.
