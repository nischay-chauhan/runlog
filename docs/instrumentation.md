# Instrument your agent in 10 minutes

This guide takes an agent that calls an LLM SDK and turns it into a
deterministic pytest regression test. For the complete surface, see
[Capabilities](capabilities.md), the [CLI reference](cli.md), and the
[Python API reference](api.md).

The short version:

```text
install extra -> runlog init -> wrap the client -> record once -> replay in CI
```

You do not need to rewrite the agent or replace its SDK. Runlog wraps the
client, model, runner, HTTP session, or tool function and records the calls
that pass through it.

## 0. Install the package and the matching extra

Runlog is not on PyPI yet, so install it from the repository:

```bash
uv add --dev "runlog-dev[openai] @ git+https://github.com/nischay-chauhan/runlog.git"
```

Swap `openai` for the extra you need:

| Agent stack | Extra |
|---|---|
| OpenAI Chat Completions / Responses | `openai` |
| Anthropic Claude | `anthropic` |
| Google Gemini (`google-genai`) | `gemini` |
| LangChain chat models | `langchain` |
| OpenAI Agents SDK | `openai-agents` |
| LiteLLM | `litellm` |
| `httpx` or `requests` | `http` |
| `runlog watch` | `watch` |

Multiple extras can be combined, for example
`"runlog-dev[openai,http]"`. The import name is always `runlog`.

## 1. Initialize the project

```bash
uv run runlog init
```

This creates `.runlog/cassettes/` and appends a `[tool.runlog]` section to
`pyproject.toml` if one is missing. Add `--with-action` to also write a GitHub
Actions workflow:

```bash
uv run runlog init --with-action
```

The generated configuration looks like this:

```toml
[tool.runlog]
mode = "replay"
cassette-dir = ".runlog/cassettes"
strict = true
warn-cassette-kb = 256
history-limit = 20
```

`strict = true` means replay fails if the agent makes fewer calls than the
cassette recorded. That is usually the regression you want to catch. Keep
`mode = "replay"` in the committed config so CI is deterministic; recording is
an explicit command-line action.

## 2. Wrap the client inside the case

The important rule: **create the instrumented client inside the
`with runlog.case(...)` block**. The adapter is bound to that case; a client
created at import time cannot be recorded.

Given this agent:

```python
# agent.py
from openai import OpenAI


def answer(question: str, client: OpenAI) -> str:
    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": question}],
    )
    return response.choices[0].message.content or ""
```

write one pytest test:

```python
# tests/test_agent.py
from openai import OpenAI
from runlog import instrument

from agent import answer


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        client = instrument(OpenAI(), case)
        result = answer("How much did we refund in November 2026?", client)

    runlog.assert_snapshot(result)
```

`instrument(target, case)` detects the target type and returns a proxy with the
same call shape. If auto-detection is ambiguous, use the specific adapter
function instead:

```python
from runlog import instrument_openai

client = instrument_openai(OpenAI(), case, name_prefix="support")
```

## 3. Record once

Recording performs the real calls, so it needs credentials and network access:

```bash
OPENAI_API_KEY=sk-... uv run pytest tests/test_agent.py --runlog-record
```

Two files now exist:

```text
.runlog/cassettes/refund_question.json   # commit this
tests/test_agent.py                      # update or add the test
```

Review the cassette before committing. It contains the request fingerprint,
response, token usage, duration, and the final snapshot. Secret-looking keys
are redacted automatically, and you can add regexes:

```toml
[tool.runlog]
redact = ["sk-[A-Za-z0-9]+", "Bearer [A-Za-z0-9._-]+"]
```

Redaction runs before the request is hashed, so keep the same `redact` config
in every environment.

## 4. Replay forever

```bash
uv run pytest tests/test_agent.py --runlog-replay
```

Replay never calls the real client. It returns the recorded response after
verifying the step type, name, and request fingerprint. You can run it with no
API key and no network:

```bash
env -u OPENAI_API_KEY uv run pytest tests/test_agent.py --runlog-replay
```

If the agent changes behavior, you get an actionable failure:

```text
ReplayMismatch: case 'refund_question': request changed at step 0
(openai.chat.completions). Re-record with --runlog-update.
```

After an intentional change, re-record and review the diff:

```bash
OPENAI_API_KEY=sk-... uv run pytest tests/test_agent.py --runlog-update
git diff .runlog/cassettes/refund_question.json
```

## 5. Pick the right adapter

`instrument()` handles the common shapes automatically. The table shows what
is wrapped and what replay returns.

| Target | Auto-detected by | Recorded step |
|---|---|---|
| OpenAI / AsyncOpenAI | `chat.completions` or `responses` | `openai.chat.completions`, `openai.responses` |
| Anthropic / AsyncAnthropic | `messages.create` | `anthropic.messages` |
| `google.genai.Client` | `models.generate_content` | `gemini.models.generate_content` |
| LangChain chat model | `invoke` and `ainvoke` | `langchain.chat` |
| OpenAI Agents `Runner` | `run` and `run_sync` | `openai_agents.model`, `openai_agents.tool.*` |
| OpenAI Agents `Agent` | `tools` plus `model` or `handoffs` | mutates the agent in place |
| LiteLLM module | `completion` and `acompletion` | `litellm.completion` |
| `httpx.Client` / `requests.Session` | a callable `request` | `http.GET`, `http.POST`, ... |
| Python callable | fallback | the function's name |

Replay rebuilds SDK response objects when the SDK is installed. If it is not,
replay returns the recorded JSON dictionary. Install the matching extra in CI
if your test asserts on SDK types.

### OpenAI

```python
from openai import AsyncOpenAI
from runlog import instrument

with runlog.case("streaming_free") as case:
    client = instrument(AsyncOpenAI(), case)
    response = await client.responses.create(model="gpt-4.1-mini", input="Hello")
```

Sync and async clients are both supported. Streaming responses are not recorded
in v0.2; use a non-streaming call in regression tests.

### LangChain

```python
from langchain_openai import ChatOpenAI
from runlog import instrument

with runlog.case("chat") as case:
    model = instrument(ChatOpenAI(model="gpt-4.1-mini"), case)
    message = model.invoke("Hello")
```

Wrap the model **after** `bind_tools()` or `with_structured_output()`:

```python
model = instrument(
    ChatOpenAI(model="gpt-4.1-mini").bind_tools([lookup_customer]),
    case,
)
```

`invoke` and `ainvoke` are recorded. Callback handlers are excluded from the
request fingerprint because they are runtime objects, not model inputs.
`batch` and `stream` are not instrumented yet.

### Anthropic

```python
from anthropic import Anthropic
from runlog import instrument

with runlog.case("claude") as case:
    client = instrument(Anthropic(), case)
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=256,
        messages=[{"role": "user", "content": "Hello"}],
    )
```

### Google Gemini

```python
from google import genai
from runlog import instrument

with runlog.case("gemini") as case:
    client = instrument(genai.Client(), case)
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents="Hello",
    )
```

Both `client.models.generate_content` and `client.aio.models.generate_content`
are wrapped.

### OpenAI Agents SDK

```python
from agents import Agent, Runner
from runlog import instrument

agent = Agent(name="support", instructions="Answer refund questions.")

with runlog.case("support") as case:
    runner = instrument(Runner, case)
    result = runner.run_sync(agent, "How much did we refund in November?")
```

`instrument_agent(agent, case)` is also available when you want to wrap an
agent directly. The runner adapter records the model responses and each tool
invocation, and stores the run input on the cassette.

### LiteLLM

```python
import litellm
from runlog import instrument

with runlog.case("litellm") as case:
    client = instrument(litellm, case)
    response = client.completion(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": "Hello"}],
    )
```

LiteLLM's reported `response_cost` is stored when present.

### HTTP APIs

HTTP calls are recorded as tool steps, which makes API-backed tools replayable
without a network:

```python
import httpx
from runlog import instrument

with runlog.case("customer_lookup") as case:
    client = instrument(httpx.Client(), case)
    response = client.get("https://api.example.com/customers/42")
    customer = response.json()
```

Replay returns a lightweight `ReplayedHTTPResponse` with `status_code`,
`headers`, `text`, `content`, `url`, `json()`, and `raise_for_status()`. It
implements the common read surface, not every method of `requests.Response` or
`httpx.Response`.

### Custom Python tools

If the agent calls a function directly, wrap the function:

```python
from runlog import instrument_tool

with runlog.case("lookup") as case:
    lookup = instrument_tool(case, name="lookup_customer")(lookup_customer)
    customer = lookup("cust_42")
```

Sync and async functions are supported. Arguments are bound with
`inspect.signature` so they are reviewable in the cassette.

## 6. Put replay in CI

Commit the cassette, then run replay on every pull request:

```yaml
- run: uv sync --frozen --extra openai
- run: uv run pytest --runlog-replay
```

`runlog init --with-action` writes a ready-made workflow using the composite
action in `action.yml`. The action replays cassettes and can post a behavioral
and cost summary on the PR:

```yaml
- uses: nischay-chauhan/runlog@main
  with:
    cassette-dir: .runlog/cassettes
    fail-on-warnings: "true"
```

Useful local commands after the suite exists:

```bash
uv run runlog list
uv run runlog show refund_question
uv run runlog insights refund_question
uv run runlog diff refund_question another_case --format markdown
uv run runlog report --all
```

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Runlog is disabled` | No mode selected | Pass `--runlog-record`, `--runlog-replay`, or `--runlog-update` |
| `no cassette for case ...` | Replaying before recording | Record once, or point `--runlog-dir` at the committed cassettes |
| `request changed at step N` | Prompt, tool args, or model params changed | Review the cassette diff; re-record with `--runlog-update` if intentional |
| `replayed N of M recorded steps` | Agent took a different branch | Check the conditional path; use `--runlog-no-strict` only when fewer steps are expected |
| Replay returns a dict | SDK extra is not installed in the replay environment | Install the extra, or assert on the recorded JSON instead |
| Timestamps/UUIDs change the hash | Dynamic data is part of the request | Make the input deterministic or keep it out of the request payload |
| Streaming test cannot replay | Streaming is not recorded | Use a non-streaming call in the regression test |

## Checklist

- [ ] Install the matching extra in the environment that runs replay.
- [ ] Run `runlog init` and commit `[tool.runlog]`.
- [ ] Instrument the client, model, runner, or tool inside `runlog.case(...)`.
- [ ] Record once, review the cassette, and commit it.
- [ ] Replay with no API key and no network in CI.
- [ ] Configure redaction for provider keys and tokens.
- [ ] Re-record intentionally with `--runlog-update` and review the diff.

That is the whole loop. If you can record one case and replay it in CI, the
rest of the suite is repetition.
