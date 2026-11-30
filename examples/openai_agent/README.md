# OpenAI adapter example

A small agent instrumented with
[`instrument_openai`](../../src/runlog/adapters/openai.py). The client is a
deterministic stand-in that returns real `ChatCompletion` objects, so the demo
runs offline with no API key. Replay rebuilds the same SDK types from the
cassette.

```text
agent.py              instrumented agent + offline OpenAI-shaped client
test_openai_agent.py  one pytest case using the runlog fixture
cassettes/            the committed recording
```

## Replay the committed cassette

```bash
uv sync --extra openai
uv run pytest examples/openai_agent \
  --runlog-replay \
  --runlog-dir examples/openai_agent/cassettes
```

Replay never executes the client: the `demo.chat.completions` and `run_sql`
steps come from the JSON cassette.

## Re-record after changing the agent

```bash
uv run pytest examples/openai_agent \
  --runlog-record \
  --runlog-dir examples/openai_agent/cassettes
```

## Inspect the recording

```bash
uv run runlog show refund_question --dir examples/openai_agent/cassettes
uv run runlog report refund_question \
  --dir examples/openai_agent/cassettes \
  --out examples/openai_agent/refund_question-report.html
```

The report is a single self-contained HTML file. It is gitignored by default,
so it stays local evidence rather than a committed artifact.

## Use a real client

Replace the fake with `OpenAI()`; `answer()` wraps it with `instrument_openai`
before the first call:

```python
from openai import OpenAI


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        result = answer("How much did we refund in November 2026?", case, OpenAI())
    runlog.assert_snapshot(result)
```

The adapter records `client.chat.completions.create` and
`client.responses.create`, sync or async. Other namespaces are delegated to the
wrapped client untouched.
