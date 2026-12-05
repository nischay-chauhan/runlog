# Runlog

**Pytest for AI agents.** Record an agent run once, replay it deterministically
in CI, and fail when behavior changes unexpectedly.

[Capabilities](capabilities.md){ .md-button .md-button--primary }
[Python API](api.md){ .md-button }
[CLI reference](cli.md){ .md-button }

Runlog is a pytest plugin for regression-testing agents. It records every LLM
call and tool call into a reviewable JSON **cassette**, then replays those
responses without touching the network. If the agent sends a different request,
takes a different path, or returns a different final answer, the test fails with
the step that changed.

It is local-first: no account, server, database, or hosted dashboard. Cassettes
live next to your tests and can be reviewed in a pull request.

## Why agents need this

Normal unit tests assume deterministic code. Agents are different:

- the same prompt returns different wording;
- a tool call changes shape or disappears;
- a prompt edit fixes one case and silently regresses another;
- reproducing a failure means paying for the same tokens again;
- a final-answer snapshot hides *where* the run diverged.

Runlog pins the full execution path, not just the final answer.

## Quickstart

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Runlog is not on
PyPI yet, so install from source:

```bash
git clone https://github.com/nischay-chauhan/runlog.git
cd runlog
uv sync
```

Replay the bundled example with no API key and no network:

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

Inspect the recording:

```bash
uv run runlog show refund_question --dir examples/sql_agent/cassettes
uv run runlog report refund_question --dir examples/sql_agent/cassettes
```

## The loop

```text
record:  pytest --runlog-record   ->  the agent runs for real, cassette is written
replay:  pytest --runlog-replay   ->  the agent runs from the cassette, no network
update:  pytest --runlog-update   ->  intentionally re-record after a change
```

A test looks like this:

```python
def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        result = answer("How much did we refund in November 2026?", case)

    runlog.assert_snapshot(result)
```

For an SDK-backed agent, wrap the client, model, runner, HTTP session, or tool
with `instrument(...)`:

```python
from openai import OpenAI
from runlog import instrument


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        client = instrument(OpenAI(), case)
        result = answer(client)
    runlog.assert_snapshot(result)
```

`instrument()` auto-detects OpenAI, Anthropic, Google Gemini, LangChain,
OpenAI Agents SDK, LiteLLM, `httpx`/`requests`, and Python callables.

## What you can do

| Area | What Runlog provides |
|---|---|
| Regression testing | Record/replay LLM and tool calls, request fingerprint checks, strict execution-path validation |
| Snapshots | Exact final-output diffs and optional LLM-judge semantic assertions |
| Instrumentation | Auto-dispatcher plus adapters for 7 SDK/HTTP targets and custom tools |
| Inspection | `runlog list`, `show`, `insights`, and self-contained HTML reports |
| Comparison | Structural cassette diffs in text, Markdown, or JSON; history diffs |
| Diagnostics | Context bloat attribution, duplicate/loop detection, latency and overhead breakdown, truncation and redaction audits |
| Cost | Offline model pricing, token/cost deltas, suite totals, custom price overrides |
| CI | Pytest-native workflow, `runlog pr-summary`, and a composite GitHub Action with PR comments |
| Safety | Secret redaction before hashing, cassette size guards, path-safe case names |

See [Capabilities](capabilities.md) for the complete feature guide, [CLI
reference](cli.md) for every command and flag, and [Python API](api.md) for
signatures and examples.

## Documentation map

- [Capabilities](capabilities.md) — everything Runlog can do, with examples.
- [Instrument your agent in 10 minutes](instrumentation.md) — the practical
  adapter walkthrough.
- [Configuration](configuration.md) — `[tool.runlog]`, environment variables,
  precedence, pricing, redaction, and size limits.
- [CLI reference](cli.md) — all commands, options, output formats, and exit
  codes.
- [Python API reference](api.md) — public classes, methods, and helpers.
- [Cassette format](cassette-format.md) — schema v1, hashing, matching, and
  compatibility.
- [CI and GitHub Action](ci.md) — replay in CI, PR summaries, and reports.
- [Architecture](architecture.md) — how record/replay and adapters work
  internally.
- [Limitations](limitations.md) — honest boundaries and current non-goals.
- [Roadmap](roadmap.md) — what is done and what comes next.
- [Original specification](spec.md) — the v0.1 contract, kept for history.

## Status

Alpha (`runlog-dev` 0.2.0). The cassette `schema_version = 1` contract is
preserved. PyPI publishing and the pytest plugin listing are still pending, so
install from git or from a source checkout. The public Python API is documented
but may evolve before 1.0.

## License

MIT. See [LICENSE](https://github.com/nischay-chauhan/runlog/blob/main/LICENSE).
