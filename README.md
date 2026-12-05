# Runlog

**Pytest for AI agents.** Record an agent run once, replay it deterministically in CI, and fail when behavior changes unexpectedly.

> **Status: alpha.** Core record/replay, 7 SDK/HTTP adapters, behavioral insights, cassette diffing, run history, LLM-judge scoring, `runlog watch`, HTML reports, and a GitHub Action are implemented and tested. PyPI publishing is next; the cassette `schema_version = 1` contract is preserved.

## The problem

Agent tests are flaky in a way normal tests are not:

- the model returns a different answer for the same prompt;
- a tool call changes shape;
- a prompt edit silently regresses one case while fixing another;
- debugging means re-running the agent and paying for tokens again.

Mocking the whole SDK by hand is tedious, and snapshotting only the final answer hides *where* the run diverged.

Runlog records the whole execution path — every LLM call and tool call — into a reviewable JSON cassette. Replay returns those recorded responses without touching the network, so tests are fast, cheap, and deterministic. If the request changes, replay fails with the step and a readable message instead of silently passing.

## How it works

```text
record:  pytest --runlog-record   →  agent runs for real, cassette is written
replay:  pytest --runlog-replay   →  agent runs against the cassette, no network
update:  pytest --runlog-update   →  intentionally re-record after a change
```

A test looks like this:

```python
def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        result = answer("How much did we refund in November 2026?", case)

    runlog.assert_snapshot(result)
```

The cassette stores each step's request fingerprint, response, token usage, cost, and duration:

```text
.runlog/cassettes/refund_question.json
```

### Automatic SDK instrumentation

Manual `case.llm(...)` calls are fine for simple agents. For an SDK-backed
agent, wrap the client, model, runner, HTTP session, or tool with `instrument(...)`:

```python
from openai import OpenAI
from runlog import instrument


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        client = instrument(OpenAI(), case)
        result = answer(client)
    runlog.assert_snapshot(result)
```

`instrument(target, case)` auto-detects **OpenAI** (Chat Completions + Responses API), **Anthropic** (`messages.create`), **Google Gemini** (`google-genai`), **LangChain** (`invoke`/`ainvoke`), **OpenAI Agents SDK** (`Runner.run`/`run_sync` & `Agent`), **LiteLLM** (`completion`/`acompletion`), **httpx / requests** (recorded as tool steps), and Python callables. Specific `instrument_*` functions are also exported from `runlog` and `runlog.adapters`. During replay, recorded JSON is rebuilt into the SDK's response types when installed.

See [`docs/instrumentation.md`](docs/instrumentation.md) for a step-by-step
10-minute guide covering every adapter, CI setup, and troubleshooting.

For non-deterministic wording, use semantic snapshot assertions:

```python
runlog.assert_semantic_snapshot(result, model="gpt-4o-mini", threshold=0.8)
```

## Documentation

- [Capabilities](docs/capabilities.md) — the complete feature guide.
- [Instrument your agent in 10 minutes](docs/instrumentation.md) — practical
  adapter walkthrough.
- [Configuration](docs/configuration.md) — modes, paths, redaction, pricing,
  size limits, and history.
- [CLI reference](docs/cli.md) — every command, option, output format, and exit
  code.
- [Python API reference](docs/api.md) — public classes, methods, adapters, and
  helpers.
- [Cassette format v1](docs/cassette-format.md) — schema, hashing, and matching.
- [CI and GitHub Action](docs/ci.md) — replay in CI, PR summaries, and reports.
- [Architecture](docs/architecture.md) and [Limitations](docs/limitations.md).

The same documentation is published as a GitHub Pages site:
<https://nischay-chauhan.github.io/runlog/>.

## Quickstart

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Runlog is not on PyPI yet, so install from source:

```bash
git clone https://github.com/nischay-chauhan/runlog.git
cd runlog
uv sync
```

Replay the bundled example (no API key, no network):

```bash
uv run pytest examples/sql_agent \
  --runlog-replay \
  --runlog-dir examples/sql_agent/cassettes
```

Record it again after changing the agent:

```bash
uv run pytest examples/sql_agent \
  --runlog-record \
  --runlog-dir examples/sql_agent/cassettes
```

Inspect the cassette:

```bash
uv run runlog show refund_question --dir examples/sql_agent/cassettes
uv run runlog report refund_question --dir examples/sql_agent/cassettes
```

There is also an OpenAI adapter demo with a committed cassette. It uses real
SDK response types but a deterministic offline client:

```bash
uv sync --extra openai
uv run pytest examples/openai_agent \
  --runlog-replay \
  --runlog-dir examples/openai_agent/cassettes
```

## Configuration

Runlog reads `[tool.runlog]` from the nearest `pyproject.toml`:

```toml
[tool.runlog]
mode = "replay"                 # off | record | replay | update
cassette-dir = ".runlog/cassettes"
strict = true                   # fail if replay uses fewer steps than recorded
redact = ["sk-[A-Za-z0-9]+"]    # regexes applied to recorded strings
warn-cassette-kb = 256          # warn in insights/reports above this size
max-cassette-kb = 1024          # optional hard cap on recorded cassette size
history-limit = 20              # archived runs kept per case (0 disables)

[tool.runlog.pricing."my-custom-model"]
input = 0.50                    # USD per 1M input tokens
output = 2.00                   # USD per 1M output tokens
```

Precedence: explicit flags → environment variables → `pyproject.toml` → defaults.

| Setting | Environment variable |
|---|---|
| `mode` | `RUNLOG_MODE` |
| `cassette-dir` | `RUNLOG_CASSETTE_DIR` |

Secret-looking keys (`api_key`, `authorization`, `password`, `token`, …) are redacted automatically.

## CLI

```text
runlog init       [--dir PATH] [--with-action] [--force]  Initialize config, cassettes, and CI
runlog list       [--dir PATH] [--json]               List cassettes with tokens, cost, size, and warnings
runlog show       CASE [--dir PATH] [--json]          Show a step-by-step timeline and diagnostics
runlog insights   [CASE] [--dir PATH] [--json]        Analyze context bloat, loops, bottlenecks, and cost
runlog diff       LEFT RIGHT [--format text|markdown|json] [--exit-code]  Diff two cassettes or files
runlog history    CASE [--diff N] [--json]            List archived runs or diff against a past run
runlog judge      CASE --new-output TEXT [--model M] [--threshold 0.8] [--json]  Score semantic equivalence
runlog watch      [--dir PATH]                        Watch cassettes and print live insight diffs
runlog pr-summary [--base-ref REF] [--base-dir DIR] [--format markdown|json] [--out F] [--fail-on-warnings]
runlog report     [CASE | --all] [--dir PATH] [--out F]  Write a self-contained HTML case or suite report
```

See [`docs/cli.md`](docs/cli.md) for every option, output shape, and exit code.

## Design principles

1. **Local-first.** No account, server, or database. Cassettes are JSON files you can review and commit.
2. **pytest-native.** The test runner you already use is the interface. No new CI system.
3. **Fail loudly.** A changed request, a missing step, or an unused recorded step is an error unless you opt out.
4. **Small surface.** Record, replay, diff, report. The dashboard can wait.
5. **Safe by default.** Redaction before writing; no secrets in cassettes.

## What works today

- [x] Versioned cassette schema and atomic JSON storage
- [x] Record and replay of LLM and tool calls (with optional `capture_errors=True` and `case.set_input(...)`)
- [x] Request-fingerprint validation with unified request diffs and execution-path divergence traces
- [x] Behavioral & cost insights engine (context bloat attribution, duplicate/loop detection, latency & framework overhead breakdown, truncation & redaction audits)
- [x] Offline model pricing registry with automatic `cost_usd` estimation and `[tool.runlog.pricing]` overrides
- [x] Structural `runlog diff` (text, PR-ready Markdown, JSON) with step alignment and token/cost deltas
- [x] Final-output snapshots with unified diffs
- [x] Strict mode (detects unused recorded steps)
- [x] Secret redaction by key and regex
- [x] Cassette size guard (`warn-cassette-kb` / `max-cassette-kb`)
- [x] pytest plugin (`runlog` fixture, `--runlog-*` flags, and session savings/warnings summary)
- [x] CLI: `init`, `list`, `show`, `insights`, `diff`, `history`, `judge`, `watch`, `pr-summary`, `report`
- [x] Self-contained HTML reports with latency breakdown bar, token trajectory SVG chart, insights panel, and step filtering
- [x] Adapters: `instrument()` auto-dispatcher plus OpenAI, Anthropic, Google Gemini, LangChain, OpenAI Agents SDK, LiteLLM, `httpx`/`requests`, and `instrument_tool`
- [x] Semantic snapshot assertions (`assert_semantic_snapshot` / `runlog judge`)
- [x] Versioned run history (`.history/<case>/`) and live `runlog watch`
- [x] GitHub Action (`action.yml`) with PR summary comments (`runlog pr-summary`)
- [x] Async record/replay and SDK-object deserialization
- [x] Offline adapter demo with a committed cassette
- [x] Comprehensive capabilities, CLI, configuration, and API documentation with a GitHub Pages site
- [x] Unit + integration tests, ruff, mypy, GitHub Actions

## Next

- [ ] pytest plugin listing and PyPI release
- [ ] TypeScript SDK
- [ ] Benchmark: overhead, determinism, regressions caught

See [`docs/roadmap.md`](docs/roadmap.md) for the milestone plan.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

The adapter tests that use real OpenAI/LangChain types need the optional
extras; the coverage job installs them:

```bash
uv sync --extra openai --extra langchain
uv run coverage run -m pytest && uv run coverage report
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the project layout and PR checklist.

## License

MIT. See [`LICENSE`](LICENSE).
