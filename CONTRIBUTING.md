# Contributing to Runlog

Thanks for taking the time to contribute. This project is pre-alpha, so the
best contributions right now are bug reports, design feedback, adapters, and
tests that expose real agent failures.

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development setup

Requirements: Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/nischay-chauhan/runlog.git
cd runlog
uv sync
```

Run the checks:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

The coverage gate and the real-SDK compatibility tests need the optional
extras:

```bash
uv sync --extra openai --extra langchain
uv run coverage run -m pytest && uv run coverage report
```

Install the pre-commit hooks (optional but recommended):

```bash
uv run pre-commit install
```

## Project layout

```text
src/runlog/           library code (src layout, typed)
src/runlog/adapters/  SDK and HTTP instrumentation proxies
tests/unit/           fast unit tests
tests/integration/    pytest-plugin tests via pytester
tests/adapters/       real-SDK compatibility tests (optional extras)
examples/             runnable agents and committed cassettes
docs/                 guides, CLI/API reference, format, architecture, roadmap
mkdocs.yml            GitHub Pages documentation site
```

Design rules:

- `src/runlog/cassette.py` owns the schema; do not duplicate validation.
- `recorder.py` owns record/replay behavior; adapters should be thin.
- Every new failure path needs a test and a readable error message.
- Public functions and classes need type hints and docstrings.
- Keep the dependency surface small. New runtime dependencies need a strong
  reason and a discussion in an issue.

## Good first issues

- Add a benchmark script for recorder overhead and replay determinism.
- Add a third public example agent (support or coding) with a committed cassette.
- Improve the HTML report's mobile layout and accessibility.
- Add more adapter compatibility tests across SDK versions.
- Improve error messages when an SDK response cannot be rebuilt during replay.

## Pull request checklist

- [ ] The change is scoped to one problem.
- [ ] Tests cover the new behavior and the failure path.
- [ ] `uv run pytest`, `ruff check`, `ruff format --check`, and `mypy src` pass.
- [ ] Public API changes are reflected in `README.md` and `docs/`.
- [ ] Cassette changes are intentional and the JSON diff is included.
- [ ] No secrets, tokens, or real customer data are committed.

## Commit style

Use [Conventional Commits](https://www.conventionalcommits.org/):

```text
feat(plugin): add --runlog-no-strict
fix(replay): report the expected step name
docs: document cassette redaction
test: cover failed recording
```

## Cassette changes

Cassettes are reviewable fixtures. When a change intentionally alters agent
behavior:

1. run `pytest --runlog-update`;
2. inspect the JSON diff;
3. include the cassette in the PR;
4. explain why the new behavior is correct.

Do not hand-edit `request_hash` values. Re-record instead.

## Reporting bugs

Open an issue with:

- the Runlog version (`runlog --version`);
- Python and pytest versions;
- the smallest cassette and test that reproduces the problem;
- the expected and actual behavior.

Please redact secrets before attaching a cassette. Runlog redacts known secret
keys and configured regexes, but it cannot catch everything.

## Security

Do not report security issues in public. See [SECURITY.md](SECURITY.md).
