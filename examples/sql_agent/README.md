# SQL agent example

A tiny, dependency-free agent that plans a SQL query, runs it, and summarizes
the result. The point is to show the record/replay loop without an API key.

```text
agent.py              the agent (fake LLM + fake database)
test_agent.py         one pytest case
cassettes/            the committed recording
```

## Replay the committed cassette

```bash
uv run pytest examples/sql_agent \
  --runlog-replay \
  --runlog-dir examples/sql_agent/cassettes
```

No network access and no API key. The callables inside `agent.py` are never
executed during replay.

## Re-record after changing the agent

```bash
uv run pytest examples/sql_agent \
  --runlog-record \
  --runlog-dir examples/sql_agent/cassettes
```

Review the cassette diff before committing it. A changed `request_hash` is the
signal that the agent's behavior changed.

## Inspect the recording

```bash
uv run runlog show refund_question --dir examples/sql_agent/cassettes
uv run runlog report refund_question --dir examples/sql_agent/cassettes
open refund_question-report.html
```

## Adapting this to a real agent

Replace the lambdas with real calls and pass a serializer when the SDK returns
an object that is not JSON-native:

```python
response = case.llm(
    name="openai.chat",
    request={"model": "gpt-4.1-mini", "messages": messages},
    call=lambda: client.chat.completions.create(model="gpt-4.1-mini", messages=messages),
    serialize=lambda result: result.model_dump(),
)
```

Then assert on the agent's final output with `runlog.assert_snapshot(...)`.
