# Capabilities

This page is the complete guide to what Runlog can do today. It covers the
record/replay workflow, the pytest plugin, manual and automatic
instrumentation, configuration, cassettes, diagnostics, diffs, history, LLM
judging, watching, PR summaries, reports, pricing, and the current boundaries.

For exact command flags see the [CLI reference](cli.md); for signatures see the
[Python API reference](api.md).

## At a glance

| Capability | Entry points |
|---|---|
| Record and replay agent runs | `pytest --runlog-record`, `--runlog-replay`, `--runlog-update` |
| Manual LLM/tool instrumentation | `case.llm()`, `case.tool()`, async variants |
| Automatic SDK instrumentation | `instrument()`, `instrument_openai()`, `instrument_anthropic()`, `instrument_gemini()`, `instrument_chat_model()`, `instrument_agents_runner()`, `instrument_litellm()`, `instrument_httpx()`, `instrument_requests()`, `instrument_tool()` |
| Snapshot assertions | `assert_snapshot()`, `assert_semantic_snapshot()` |
| Inspect a case | `runlog list`, `runlog show`, `runlog insights` |
| Compare runs | `runlog diff`, `runlog history`, `runlog pr-summary` |
| Diagnose behavior | Duplicate calls, loops, context bloat, truncation, latency, overhead, redactions, size |
| Cost tracking | Offline pricing registry, token/cost deltas, `[tool.runlog.pricing]` |
| CI integration | `runlog init --with-action`, composite GitHub Action, PR comments |
| Evidence | Self-contained HTML case and suite reports |
| Live feedback | `runlog watch` |

## 1. The record / replay workflow

Runlog has four modes:

| Mode | Selected by | Behavior |
|---|---|---|
| `off` | default, or `mode = "off"` | `runlog.case()` raises `RunlogError`; nothing is recorded |
| `record` | `--runlog-record`, `RUNLOG_MODE=record`, or `mode = "record"` | Executes every real call, writes a new cassette, archives history |
| `replay` | `--runlog-replay`, `RUNLOG_MODE=replay`, or `mode = "replay"` | Loads the cassette; real callables are never executed |
| `update` | `--runlog-update`, `RUNLOG_MODE=update`, or `mode = "update"` | Same as record and replaces the existing cassette |

The pytest flags are mutually exclusive. They override `RUNLOG_MODE` and
`[tool.runlog].mode`.

### Recording

For every `case.llm(...)` or `case.tool(...)` call, recording:

1. redacts secret-looking keys and configured regex matches;
2. converts the request to JSON-safe data;
3. computes a canonical SHA-256 request fingerprint;
4. executes the real callable;
5. serializes the response to JSON-safe data;
6. appends a step with the request, response, usage, duration, and optional
   error.

When the `with runlog.case(...)` block exits successfully, Runlog recomputes
metrics, writes the cassette atomically, and archives a copy in history.

If the test body raises inside the block, the cassette is **not** written. A
failed recording does not overwrite a known-good cassette. Snapshot assertions
made inside the block are the exception: they save the output immediately.

### Replaying

Replay is positional, not search-based:

```text
cursor = 0
for each agent call:
    step = cassette.steps[cursor]
    require step.type == call.type
    require step.name == call.name
    require step.request_hash == hash(call.request)
    return step.response          # real callable is never invoked
    cursor += 1
on close:
    require cursor == len(steps)  # strict mode
```

This catches reordering, renamed tools, changed prompts, changed model
parameters, and skipped calls. A mismatch raises `ReplayMismatch` with the step
index, expected and actual values, a compact request diff, and a suggestion to
re-record with `--runlog-update`.

### Updating

`--runlog-update` behaves like recording and replaces the cassette. The intended
loop is:

```bash
pytest --runlog-update
git diff .runlog/cassettes/my_case.json
git add .runlog/cassettes/my_case.json
```

Review the cassette diff before committing. A changed `request_hash` is the
signal that the agent's behavior changed.

### Strict mode

Strict mode is enabled by default. On replay, if the agent makes **fewer** calls
than the cassette recorded, the case fails at context exit:

```text
case 'refund_question': replayed 2 of 3 recorded steps; the agent made fewer
calls than recorded. Use strict = false to allow this.
Unreached steps: #2 tool:run_sql
```

Making **more** calls than recorded always fails at the extra call. Disable the
fewer-calls check with `strict = false` in `[tool.runlog]` or pass
`--runlog-no-strict` to pytest.

## 2. Writing regression tests

### The pytest fixture

The plugin provides a `runlog` fixture:

```python
def test_support_answer(runlog):
    with runlog.case("support_answer") as case:
        result = agent("How do I reset my password?", case)

    runlog.assert_snapshot(result)
```

The fixture resolves configuration from pytest flags, environment variables, and
the nearest `pyproject.toml`. It also registers the `runlog` marker:

```python
@pytest.mark.runlog
def test_support_answer(runlog): ...
```

### Manual LLM calls

Use `case.llm()` when you want explicit control over what is recorded:

```python
response = case.llm(
    name="planner",
    request={"question": question},
    call=lambda: llm.complete(question),
    usage=lambda result: Usage(
        input_tokens=result.prompt_tokens,
        output_tokens=result.completion_tokens,
    ),
    serialize=lambda result: result.model_dump(),
    deserialize=lambda data: Response.model_validate(data),
)
```

- `request` is any JSON-safe value and becomes the fingerprint input.
- `call` is executed only in record/update mode.
- `usage` may be a fixed `Usage` or a callable that derives usage from the
  result. LLM steps automatically enrich missing cost from the pricing registry.
- `serialize` converts the live result to JSON-safe data before writing.
- `deserialize` rebuilds the SDK object during replay.
- `capture_errors=True` records an error step and re-raises; replay raises
  `RecordedStepError`.

Objects with `model_dump()` or `to_dict()` are converted automatically.
Unknown objects fall back to `str()`, so recording does not crash on exotic
return values.

### Manual tool calls

```python
customer = case.tool(
    name="lookup_customer",
    args={"customer_id": "cust_42"},
    call=lambda: db.lookup("cust_42"),
)
```

Tool steps have no token usage. A tool can also use `serialize` and
`deserialize` for non-JSON result objects, and `capture_errors=True` for
recorded failures.

### Async calls

Every primitive has an async variant:

```python
response = await case.llm_async(
    name="openai.chat.completions",
    request={"model": "gpt-4.1-mini", "messages": messages},
    call=lambda: client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=messages,
    ),
    usage=usage_from_openai,
)
```

`case.tool_async()` is the tool equivalent. Adapters choose the async path
automatically when the wrapped SDK method is a coroutine function.

### Case inputs

Record the initial input for human review:

```python
with runlog.case("refund_question", input={"question": question}) as case:
    ...
```

or inside the block:

```python
case.set_input({"question": question})
```

`set_input()` only writes in record/update mode. The input is redacted and made
JSON-safe like any other recorded payload.

### Exact snapshots

`assert_snapshot()` compares the final result with the recorded `output`:

```python
runlog.assert_snapshot(result)
```

- In record/update mode it stores the result and saves the cassette.
- In replay mode it prepares the actual value the same way (redaction plus JSON
  conversion) and compares it exactly.
- A mismatch raises `AssertionError` with a unified JSON diff labeled
  `<case>:recorded` and `<case>:actual`.

Because redaction runs before comparison, secrets in the actual result are
redacted too.

### Semantic snapshots

For non-deterministic wording, compare meaning instead of exact text:

```python
runlog.assert_semantic_snapshot(
    result,
    model="gpt-4o-mini",
    threshold=0.8,
)
```

- In record/update mode it stores the output and returns `None`.
- In replay mode it calls an LLM judge and returns a `JudgeResult`.
- A score below the threshold raises `AssertionError` with the score and
  reasoning.

This requires the `openai` extra and an API key. The judge is itself a network
call, so it is not offline like cassette replay. See [LLM judge](#10-llm-judge).

### Sessions without pytest

The fixture is convenient, not required:

```python
from runlog import RunlogSession
from runlog.storage import CassetteStore

session = RunlogSession(
    CassetteStore(".runlog/cassettes"),
    mode="replay",
    strict=True,
)

with session.case("refund_question") as case:
    result = agent(question, case)

session.assert_snapshot(result)
```

## 3. Instrumentation adapters

### The auto-dispatcher

`instrument(target, case)` inspects the shape of the target and returns a
recording proxy. It checks in this order:

1. Anthropic (`messages.create`)
2. OpenAI (`chat.completions` or `responses`)
3. Google Gemini (`models.generate_content`)
4. LiteLLM (`completion` and `acompletion`)
5. LangChain (`invoke` and `ainvoke`)
6. OpenAI Agents `Runner` (`run` and `run_sync`)
7. OpenAI Agents `Agent` (`tools` plus `model` or `handoffs`)
8. HTTP clients (a callable `request`; `httpx` detected by module name)
9. Python callables (wrapped with `instrument_tool`)

If detection is ambiguous, use the specific adapter. The client must be created
**inside** the `runlog.case(...)` block; the adapter is bound to that case.

```python
with runlog.case("refund_question") as case:
    client = instrument(OpenAI(), case)
    result = answer(client)
```

### Adapter matrix

| Target | Adapter | Recorded step name(s) | Replay returns |
|---|---|---|---|
| OpenAI / AsyncOpenAI | `instrument_openai` | `openai.chat.completions`, `openai.responses` | `ChatCompletion`, Responses `Response`, or dict |
| Anthropic / AsyncAnthropic | `instrument_anthropic` | `anthropic.messages` | `Message` or dict |
| `google.genai.Client` | `instrument_gemini` | `gemini.models.generate_content` | `GenerateContentResponse` or dict |
| LangChain chat model | `instrument_chat_model` | `langchain.chat` | `AIMessage` or dict |
| OpenAI Agents `Runner` | `instrument_agents_runner` | `openai_agents.model`, `openai_agents.tool.*` | SDK types or dict |
| OpenAI Agents `Agent` | `instrument_agent` | same as runner | mutates agent in place |
| LiteLLM module/client | `instrument_litellm` | `litellm.completion` | `ModelResponse` or dict |
| `httpx.Client` / `AsyncClient` | `instrument_httpx` | `http.GET`, `http.POST`, ... | `ReplayedHTTPResponse` |
| `requests` module / `Session` | `instrument_requests` | `http.GET`, `http.POST`, ... | `ReplayedHTTPResponse` |
| Python function | `instrument_tool` | function name or explicit `name` | recorded result |

SDK response objects are rebuilt lazily during replay. If the matching optional
extra is not installed in the replay environment, replay returns the recorded
JSON dictionary instead. Install the extra in CI if your assertions depend on
SDK types.

### OpenAI

```python
from openai import OpenAI
from runlog import instrument

with runlog.case("refund_question") as case:
    client = instrument(OpenAI(), case)
    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": "Hello"}],
    )
```

Supports Chat Completions and the Responses API, sync and async. Everything
except `chat.completions.create` and `responses.create` is delegated to the
wrapped client, so embeddings, files, and other namespaces keep working.

Token usage is extracted from `prompt_tokens`/`completion_tokens` or
`input_tokens`/`output_tokens`. Streaming responses are **not** recorded; use a
non-streaming call in regression tests.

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

Wraps `messages.create`, sync and async. Records input/output token usage and
rebuilds `anthropic.types.Message` during replay when the SDK is installed.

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

Wraps `client.models.generate_content` and
`client.aio.models.generate_content`, extracts `usage_metadata` token counts,
and rebuilds `GenerateContentResponse` during replay.

### LangChain

```python
from langchain_openai import ChatOpenAI
from runlog import instrument

with runlog.case("chat") as case:
    model = instrument(ChatOpenAI(model="gpt-4.1-mini"), case)
    message = model.invoke("Hello")
```

`invoke` and `ainvoke` are recorded. Callback handlers are excluded from the
request fingerprint because they are runtime objects, not model inputs.

Wrap the model **after** `bind_tools()` or `with_structured_output()`:

```python
model = instrument(
    ChatOpenAI(model="gpt-4.1-mini").bind_tools([lookup_customer]),
    case,
)
```

`batch` and `stream` are not instrumented yet. Other methods are delegated to
the wrapped model.

### OpenAI Agents SDK

```python
from agents import Agent, Runner
from runlog import instrument

agent = Agent(name="support", instructions="Answer refund questions.")

with runlog.case("support") as case:
    runner = instrument(Runner, case)
    result = runner.run_sync(agent, "How much did we refund in November?")
```

The runner adapter instruments the starting agent (its model, tools, and
handoffs) before execution. It records model responses and each tool
invocation, and stores the run input on the cassette when none is set.

`instrument_agent(agent, case)` is available when you want to wrap an agent
directly. It mutates the agent in place, so create it inside the case block.
`Runner.run_streamed` is not wrapped.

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

Wraps `completion` and `acompletion`. LiteLLM's reported `response_cost` is
stored when present; otherwise Runlog estimates cost from the model and token
counts.

### HTTP APIs

```python
import httpx
from runlog import instrument

with runlog.case("customer_lookup") as case:
    client = instrument(httpx.Client(), case)
    response = client.get("https://api.example.com/customers/42")
    customer = response.json()
```

HTTP calls are recorded as tool steps, making API-backed tools replayable
without a network. Replay returns a lightweight `ReplayedHTTPResponse` with:

- `status_code`
- `headers`
- `text`
- `content`
- `url`
- `json()`
- `raise_for_status()`

It implements the common read surface, not every method of
`requests.Response` or `httpx.Response`. Streaming HTTP responses are not
recorded.

### Custom Python tools

```python
from runlog import instrument_tool

with runlog.case("lookup") as case:
    lookup = instrument_tool(case, name="lookup_customer")(lookup_customer)
    customer = lookup("cust_42")
```

`instrument_tool` binds arguments with `inspect.signature` so the cassette
shows a named argument mapping. If binding fails, it stores positional and
keyword arguments separately. Sync and async functions are supported, and
`serialize`/`deserialize` hooks are available for non-JSON results.

### What adapters do not cover

Adapters are thin proxies around the specific methods listed above. They do not
intercept:

- streaming token APIs;
- `batch`/`stream` methods on LangChain models;
- embeddings, image, audio, file, or other SDK namespaces;
- OpenAI Agents `Runner.run_streamed`;
- HTTP streaming responses.

Use `case.llm()` / `case.tool()` directly for anything outside the adapter
surface.

## 4. Configuration

Runlog reads `[tool.runlog]` from the nearest `pyproject.toml` walking up from
the project root.

```toml
[tool.runlog]
mode = "replay"                 # off | record | replay | update
cassette-dir = ".runlog/cassettes"
strict = true                   # fail if replay uses fewer steps than recorded
redact = ["sk-[A-Za-z0-9]+"]    # regexes applied to recorded strings
warn-cassette-kb = 256          # warn above this cassette size
max-cassette-kb = 1024          # optional hard cap on recorded cassette size
history-limit = 20              # archived runs kept per case (0 disables)

[tool.runlog.pricing."my-custom-model"]
input = 0.50                    # USD per 1M input tokens
output = 2.00                   # USD per 1M output tokens
```

Precedence, highest first:

1. explicit pytest/CLI arguments;
2. environment variables;
3. `[tool.runlog]` in the nearest `pyproject.toml`;
4. built-in defaults.

| Setting | Type | Default | Environment variable |
|---|---|---|---|
| `mode` | `"off"`, `"record"`, `"replay"`, `"update"` | `"off"` | `RUNLOG_MODE` |
| `cassette-dir` | string | `.runlog/cassettes` | `RUNLOG_CASSETTE_DIR` |
| `strict` | boolean | `true` | — |
| `redact` | list of regex strings | `[]` | — |
| `warn-cassette-kb` | positive integer | `256` | — |
| `max-cassette-kb` | positive integer | unset | — |
| `history-limit` | non-negative integer | `20` | — |
| `pricing` | table of model prices | built-in registry | — |

Only `mode` and `cassette-dir` have environment variables.

Relative cassette directories resolve against the project root (the directory
containing the nearest `pyproject.toml`), not the current working directory.
This keeps `--runlog-dir` and `runlog --dir` stable when commands run from
subdirectories.

Invalid values raise `ConfigError` with the setting name. The CLI reports it as
`runlog: error: ...` and exits 1. Pytest turns it into a usage error.

See [Configuration](configuration.md) for the full reference.

## 5. Cassettes

A cassette is one JSON file per case:

```text
.runlog/cassettes/refund_question.json
```

Case names must match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and may not contain
`..`. Names become file names, so path separators and parent-directory
segments are rejected rather than sanitized.

Each cassette stores:

- `schema_version` (currently `1`);
- `case`, `created_at`, optional `git_sha`;
- optional `input` and `output` snapshots;
- an ordered list of steps, each with type, name, request fingerprint, request,
  response, usage, duration, and optional error;
- aggregate metrics and free-form metadata.

Writes are atomic: Runlog writes a temporary file and replaces the target, so an
interrupted test cannot leave a half-written cassette.

### Request fingerprints

`request_hash` is `sha256:` plus the SHA-256 of canonical JSON:

- object keys sorted;
- separators `,` and `:` without spaces;
- UTF-8 encoded;
- non-JSON values converted with the same `jsonable()` rules used for storage.

The fingerprint is independent of dictionary insertion order. Request data must
still be deterministic: timestamps, random IDs, and unordered sets can change
the hash between runs. Make inputs deterministic or keep unstable data out of
the request payload.

### Redaction

Before hashing and writing, Runlog redacts:

- keys named `access_token`, `api_key`, `apikey`, `authorization`, `password`,
  `refresh_token`, `secret`, or `token` (case-insensitive exact key match);
- every string matching a configured `redact` regex.

Matched values become `"[REDACTED]"`. Redaction happens **before** hashing, so
the same redaction configuration must be used in recording and replay. Keep
`redact` in `pyproject.toml` so it applies everywhere.

Redaction is best-effort. It does not catch secrets embedded in unexpected key
names or formats. Review cassettes before committing them, and add regexes for
your provider's token formats.

### Size guards

- `warn-cassette-kb` adds an `oversized_cassette` finding to insights and
  reports when the cassette payload reaches the threshold.
- `max-cassette-kb` raises `CassetteError` at save time when the cassette
  exceeds the limit, naming the largest step.

Large cassettes slow down git diffs and CI checkout. Keep tool responses small,
redact bulky payloads, or store large blobs outside the cassette.

### History

Record and update modes archive a copy of each cassette under:

```text
<cassette-dir>/.history/<case>/<UTC timestamp>.json
```

`history-limit` controls how many archives are kept per case. `0` disables
history. History is local files, not a database. Decide whether to commit it,
ignore it, or prune it aggressively; the default location is inside the cassette
directory.

### Schema compatibility

- Adding optional fields is backward compatible.
- Removing or renaming fields requires a new `schema_version`.
- A reader rejects an unknown `schema_version` instead of guessing.
- Unknown fields are rejected by the Pydantic models (`extra="forbid"`).

See [Cassette format v1](cassette-format.md) for the full schema.

## 6. CLI overview

The `runlog` command inspects and analyzes cassettes; it does not run tests.

| Command | Purpose |
|---|---|
| `runlog init` | Create the cassette directory, `[tool.runlog]`, and optional CI workflow |
| `runlog list` | List cassettes with steps, tokens, cost, size, and warnings |
| `runlog show` | Print a step-by-step timeline, diagnostics, and final output |
| `runlog insights` | Analyze one case or the whole suite |
| `runlog diff` | Compare two cassettes or files in text, Markdown, or JSON |
| `runlog history` | List archived runs or diff against a past run |
| `runlog judge` | Score semantic equivalence of a new output |
| `runlog watch` | Print live insight updates as cassettes change |
| `runlog pr-summary` | Compare cassette suites and emit a PR-ready summary |
| `runlog report` | Write a self-contained HTML case or suite report |

Most commands accept `--dir PATH` and use the configured cassette directory by
default. `--json` switches the human-readable commands to machine-readable
output where supported. See the [CLI reference](cli.md) for every option and
exit code.

## 7. Insights

`runlog insights` and `case.insights()` analyze saved cassettes locally and
deterministically. No network calls are made.

### Metrics

For each case, insights compute:

- step counts split into LLM and tool calls;
- input, output, and total tokens;
- recorded cost and estimated cost, with a per-step estimated flag;
- total, LLM, tool, and overhead duration;
- cassette payload size;
- redaction count;
- models used and tool call counts;
- context growth factor across LLM turns;
- per-step model, finish reason, token delta, cost, duration percentage,
  request/response sizes, duplicate reference, and redactions;
- actionable findings.

For a suite, insights aggregate cases, steps, tokens, cost, duration, payload
size, warnings, models, and a per-tool footprint (calls, total time, average
time, response bytes).

### Findings

| Code | Severity | Trigger |
|---|---|---|
| `duplicate_call` | warning | Same step type, name, and request fingerprint repeated |
| `tool_thrashing` | warning | One tool called 4 or more times in a case |
| `context_bloat` | warning | Input tokens grow at least 2.5x across LLM turns; attributes the largest tool response between turns when possible |
| `repeated_system_prompt` | info | Identical system prompt sent at least 3 times |
| `step_error` | warning | A recorded step has an error |
| `truncated_output` | warning | Finish reason is `length`, `max_tokens`, or `incomplete` |
| `latency_bottleneck` | info | Slowest step is at least 60% of runtime (only when runtime is at least 50 ms) |
| `high_overhead` | warning | At least 50 ms and at least 50% of runtime is outside recorded calls |
| `oversized_cassette` | warning | Payload reaches `warn-cassette-kb` |
| `missing_snapshot` | info | Steps exist but no final output was recorded |
| `redactions_applied` | info | One or more values were redacted |

Cost estimation is per LLM step. If a step has zero recorded cost and the model
is known, Runlog fills `cost_usd` from the pricing registry. A case is marked
`cost_is_estimated` if any step was estimated; the effective cost then uses the
enriched totals. An estimated cost is prefixed with `~` in CLI output.

### JSON output

`runlog insights CASE --json` prints one `CaseInsights` object.
`runlog insights --json` prints a `SuiteInsights` object with nested cases and
tools. Both are stable enough for CI scripts, but treat them as alpha.

## 8. Structural diffs

`runlog diff LEFT RIGHT` compares two cassettes. Each side can be:

- a case name in the configured cassette directory;
- a path to a cassette JSON file.

Steps are aligned by `(type, name)` using a sequence matcher, so inserted or
removed steps are reported as `added` or `removed` instead of shifting every
later step. Aligned steps can be:

| Status | Meaning |
|---|---|
| `unchanged` | Same request and response |
| `request_changed` | Request fingerprint or request payload differs |
| `response_changed` | Response payload differs |
| `both_changed` | Both request and response differ |
| `added` | Step exists only on the right |
| `removed` | Step exists only on the left |

The diff includes:

- step, LLM, and tool count deltas;
- input/output token deltas;
- cost and duration deltas;
- payload size delta;
- per-step request and response unified diffs (limited to 40 lines);
- a final-output unified diff;
- a behavioral summary.

Output formats:

```bash
runlog diff old_case new_case
runlog diff old_case new_case --format markdown
runlog diff old_case new_case --format json
runlog diff old_case new_case --exit-code
```

`--exit-code` exits 1 when differences are detected. Note that `has_changes`
covers step request/response changes and final-output changes; a change only in
token counts, cost, or duration does not by itself set the exit code, although
the deltas still appear in the output.

Markdown output is designed for PR comments and is used by `runlog pr-summary`.

## 9. Run history

Record and update modes archive cassettes automatically. `runlog history CASE`
lists archives newest first:

```text
[ 0] 2026-12-05 13:42:01   3 steps (2L/1T)     842 tok  $0.0041    1204 ms
[ 1] 2026-12-04 18:10:44   3 steps (2L/1T)     801 tok  $0.0039    1180 ms
```

- `--json` prints the entries as JSON.
- `--diff N` compares history entry `N` against the current cassette and prints
  a text diff. `0` is the newest archived run.
- `N` out of range raises `CassetteNotFound`.

History is not a replacement for git: it is a local convenience for comparing a
new recording with recent runs.

## 10. LLM judge

`runlog judge CASE --new-output TEXT` asks an LLM to score how semantically
equivalent a new output is to the recorded output.

```bash
runlog judge refund_question \
  --new-output "You refunded $980.50 in November 2026." \
  --model gpt-4o-mini \
  --threshold 0.8
```

- The judge prompt asks for a JSON object with `score` (0.0–1.0) and
  `reasoning`.
- The score is clamped to the range and compared with the threshold.
- The command exits 0 when equivalent and 1 when not equivalent.
- `--json` prints the full `JudgeResult`, including both outputs.
- `--api-key` overrides the OpenAI key; otherwise the OpenAI SDK uses its normal
  environment configuration.
- The CLI does not expose `base_url`; the Python API does.

`assert_semantic_snapshot()` uses the same judge inside pytest. Recording stores
the output; replay performs the judge call. This is the one feature that needs
network access during replay.

The judge requires the `openai` extra:

```bash
uv sync --extra openai
```

## 11. Watch mode

`runlog watch` watches the cassette directory and prints a compact line for each
valid JSON cassette change:

```text
[13:42:07] refund_question  3 steps  842 tok  $0.0041  1204ms  ✓ no warnings
[13:42:19] refund_question  3 steps  910 tok  $0.0045  1280ms  WARN new: Context grew 2.7x across LLM turns
```

It compares the new warning codes with the previous analysis for that case and
reports appeared warnings, the first current warning, or resolved warnings. It
does not run tests or replay agents. Press Ctrl+C to stop.

Requires the `watch` extra:

```bash
uv sync --extra watch
```

## 12. PR summaries and the GitHub Action

`runlog pr-summary` compares the current cassette directory with a base
directory or git revision:

```bash
runlog pr-summary --base-ref origin/main
runlog pr-summary --base-dir /tmp/base-cassettes --format json
runlog pr-summary --fail-on-warnings
```

It classifies cases as added, removed, changed, or unchanged, includes a
suite-level metrics table, embeds per-case diffs in collapsible sections, and
lists behavioral warnings. The Markdown starts with the marker
`<!-- runlog-pr-summary -->`, which the Action uses to update an existing PR
comment instead of posting duplicates.

`--base-ref` loads cassettes from git with `git ls-tree` and `git show`, so the
ref must exist locally. In CI, fetch enough history (`fetch-depth: 0`) or pass
`--base-dir`. Only top-level `*.json` files in the cassette directory are
compared; invalid files are skipped.

`--fail-on-warnings` exits 1 when the head suite has any behavioral warning.
It does not fail on added, removed, or changed cassettes by itself.

### Composite Action

`action.yml` provides a composite GitHub Action:

```yaml
- uses: nischay-chauhan/runlog@main
  with:
    cassette-dir: .runlog/cassettes
    fail-on-warnings: "true"
```

| Input | Default | Behavior |
|---|---|---|
| `cassette-dir` | `.runlog/cassettes` | Cassette directory |
| `base-ref` | PR base SHA, else `HEAD~1` | Git ref for the base suite |
| `pytest-args` | `--runlog-replay` | Arguments to pytest; empty string skips pytest |
| `fail-on-warnings` | `"false"` | Pass `--fail-on-warnings` to `runlog pr-summary` |
| `comment-pr` | `"true"` | Post or update a PR comment |
| `github-token` | `${{ github.token }}` | Token used for PR comments |

The Action runs `uv run pytest` / `uv run runlog` when `uv` and `uv.lock` are
present, and falls back to bare `pytest` / `runlog` otherwise. It writes the
summary to the GitHub step summary and, on pull requests, posts or updates the
PR comment.

Required workflow permissions:

```yaml
permissions:
  contents: read
  pull-requests: write
```

Use `actions/checkout` with `fetch-depth: 0` so `runlog pr-summary` can read the
base revision. See [CI and GitHub Action](ci.md) for complete workflow examples.

## 13. HTML reports

`runlog report` writes a single self-contained HTML file with no external
assets, so it can be attached to a CI run or opened offline.

Single case:

```bash
runlog report refund_question
runlog report refund_question --out reports/refund_question.html
```

Suite:

```bash
runlog report --all --out reports/runlog-suite.html
```

Default outputs are `<case>-report.html` and `runlog-suite-report.html`.

A case report includes:

- headline metrics: steps, tokens, duration, cost, cassette size, context
  growth;
- an execution latency breakdown bar for LLM, tool, and overhead time;
- a token trajectory SVG chart when at least two LLM steps have usage;
- an insights and diagnostics panel;
- the case input, if recorded;
- filter buttons for all/LLM/tool/warnings;
- a text search box and expand/collapse controls;
- expandable request/response payloads, errors, model badges, finish reasons,
  duplicate markers, and estimated-cost labels;
- the final output.

A suite report includes suite totals, a per-case table, a tool footprint table,
and suite-wide warnings. Reports honor `warn-cassette-kb` and pricing overrides.

HTML reports are generated artifacts, not committed by default (`*-report.html`
is gitignored in this repository).

## 14. Pricing

Runlog ships an offline pricing registry so token costs are useful even when an
SDK does not report a price. Prices are USD per 1M tokens and are approximate
published list prices, not billing guarantees.

| Model | Input | Output |
|---|---:|---:|
| `gpt-5` | 1.25 | 10.00 |
| `gpt-5-mini` | 0.25 | 2.00 |
| `gpt-5-nano` | 0.05 | 0.40 |
| `gpt-4.1` | 2.00 | 8.00 |
| `gpt-4.1-mini` | 0.40 | 1.60 |
| `gpt-4.1-nano` | 0.10 | 0.40 |
| `gpt-4o` | 2.50 | 10.00 |
| `gpt-4o-mini` | 0.15 | 0.60 |
| `o3` | 2.00 | 8.00 |
| `o3-mini` | 1.10 | 4.40 |
| `o4-mini` | 1.10 | 4.40 |
| `claude-opus-4` | 15.00 | 75.00 |
| `claude-sonnet-4` | 3.00 | 15.00 |
| `claude-3-7-sonnet` | 3.00 | 15.00 |
| `claude-3-5-sonnet` | 3.00 | 15.00 |
| `claude-3-5-haiku` | 0.80 | 4.00 |
| `gemini-2.5-pro` | 1.25 | 10.00 |
| `gemini-2.5-flash` | 0.30 | 2.50 |
| `gemini-2.0-flash` | 0.10 | 0.40 |

Resolution order:

1. exact model match, case-insensitive;
2. provider prefix stripped (`openai/gpt-4.1-mini` -> `gpt-4.1-mini`);
3. longest matching prefix;
4. no match -> cost 0.

Override or add prices in `pyproject.toml`:

```toml
[tool.runlog.pricing."my-custom-model"]
input = 0.50
output = 2.00
```

LiteLLM's reported `response_cost` is preserved when present. Otherwise a zero
cost with known tokens is filled from the registry.

## 15. Failure modes

| Failure | Behavior |
|---|---|
| Cassette missing in replay | `CassetteNotFound`; test fails |
| Changed request | `ReplayMismatch` with step index and request diff |
| Changed step type or name | `ReplayMismatch` with expected and actual paths |
| More calls than recorded | `ReplayMismatch` at the extra call |
| Fewer calls than recorded | `ReplayMismatch` at close in strict mode |
| Changed final output | `AssertionError` with a unified JSON diff |
| Recorded error replay | `RecordedStepError` with the recorded message |
| Recording test body fails | Cassette is not written |
| Invalid cassette JSON | `CassetteError` including the file path |
| Unsafe case name | `CassetteError` or `RunlogError` |
| Cassette exceeds hard cap | `CassetteError` naming the largest step |
| Missing optional SDK | Replay returns recorded JSON instead of an SDK object |
| Missing `watch` extra | `RunlogError` explaining the install command |
| Missing `openai` extra for judge | `RunlogError` explaining the install command |

## 16. Current boundaries

Runlog is deliberately small and local-first. The main limitations are:

- streaming is not recorded; use non-streaming calls in regression tests;
- only the documented adapter methods are instrumented;
- LangChain `batch`/`stream` are not instrumented, and models must be wrapped
  after `bind_tools()`/`with_structured_output()`;
- HTTP replay is a lightweight duck-typed response, not the full SDK response;
- replay returns plain dictionaries when the matching SDK extra is absent;
- request payloads must be deterministic; timestamps and random IDs change the
  fingerprint;
- exact snapshots compare redacted JSON, not Python object identity;
- the judge requires OpenAI access and is not offline;
- history is files, not a queryable database;
- PR summary base loading needs a local git ref or a base directory;
- diff `--exit-code` does not fail on metric-only changes;
- there is no hosted dashboard, production tracing, eval dataset platform,
  TypeScript SDK, or PyPI release yet.

See [Limitations](limitations.md) for the detailed list and workarounds.

## 17. Compatibility

- Python 3.11–3.14.
- Pytest 8+.
- Cassette schema v1.
- Optional extras: `openai`, `anthropic`, `gemini`, `langchain`,
  `openai-agents`, `litellm`, `http`, `watch`.
- Distribution name `runlog-dev`; import name `runlog`.
- MIT license.

The public Python surface is exported from `runlog` and documented in the
[Python API reference](api.md). Modules such as `runlog.storage`,
`runlog.config`, and `runlog.report` are documented for advanced use but are
not part of the top-level `__all__`.
