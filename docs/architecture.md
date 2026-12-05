# Architecture

## Module map

```text
src/runlog/
├── __init__.py        Public exports and version
├── cassette.py        Pydantic schema, hashing, JSON conversion
├── config.py          pyproject/env/flag precedence
├── recorder.py        Case + RunlogSession: record/replay state machine
├── storage.py         Atomic cassette files, summaries, history access
├── history.py         Archived run storage and retrieval
├── plugin.py          pytest options, marker, runlog fixture, summary
├── cli.py             init / list / show / insights / diff / history /
│                      judge / watch / pr-summary / report
├── report.py          Self-contained HTML case and suite rendering
├── insights.py        Behavioral, cost, latency, and payload analysis
├── diff.py            Structural cassette diffing and formatting
├── judge.py           LLM-judge semantic equivalence
├── pr_summary.py      Base/head suite comparison and PR Markdown
├── pricing.py         Offline model pricing and cost estimation
├── watcher.py         Cassette change watcher
├── init.py            Project initialization
├── tools.py           instrument_tool for Python callables
├── errors.py          Exception hierarchy
└── adapters/
    ├── __init__.py    instrument() auto-dispatcher and exports
    ├── openai.py      Chat Completions + Responses proxies
    ├── anthropic.py   Messages API proxy
    ├── gemini.py      google-genai generate_content proxy
    ├── langchain.py   Chat model invoke/ainvoke proxy
    ├── openai_agents.py  Runner/Agent model and tool instrumentation
    ├── litellm.py     completion/acompletion proxy
    └── http.py        httpx/requests HTTP tool steps
```

## Record flow

```text
pytest --runlog-record
        │
        ▼
runlog fixture ──► load_config() ──► CassetteStore
        │
        ▼
runlog.case("name") ──► new Cassette
        │
        ├── case.llm(request, call) ──► call() ──► redact + hash + append Step
        ├── case.tool(args, call)   ──► call() ──► redact + hash + append Step
        │
        ▼
context exit ──► recompute metrics ──► atomic JSON write
        │
        ▼
runlog.assert_snapshot(value) ──► set output ──► save again
```

If the test body raises, the context manager re-raises without saving. A failed
recording must not overwrite a known-good cassette.

## Replay flow

```text
pytest --runlog-replay
        │
        ▼
runlog.case("name") ──► CassetteStore.load()
        │
        ├── case.llm(request, call) ──► verify type/name/hash ──► return recorded response
        ├── case.tool(args, call)   ──► verify type/name/hash ──► return recorded response
        │
        ▼
context exit ──► strict check: cursor == len(steps)
        │
        ▼
runlog.assert_snapshot(value) ──► compare with recorded output ──► diff on mismatch
```

The real callables are never invoked in replay mode. That is the property the
integration test enforces by passing a callable that raises.

## Adapter flow

Adapters are thin proxies around SDK clients. They do not own any record/replay
state; they translate a call into `Case.llm` / `Case.tool` with three hooks:

```text
instrument_openai(OpenAI(), case)
        │
        ▼
client.chat.completions.create(...)
        │
        ▼
Case.llm(
    request = {"kwargs": ..., "args": ...},
    call    = lambda: real_create(...),
    usage   = lambda response: Usage(...),       # after a real call
    deserialize = lambda data: ChatCompletion.model_validate(data),
)
```

- `request` is the JSON-safe call shape used for the fingerprint.
- `usage` derives token counts from the live SDK object.
- `deserialize` rebuilds the SDK object from cassette JSON during replay.
  Both the OpenAI and LangChain imports are lazy, so a replay works even when
  the optional SDK is not installed (it returns plain JSON instead).

The async variants (`llm_async`, `tool_async`) follow the same path.

## Analysis and reporting flow

Everything after recording reads cassette JSON; none of it makes network calls
(except the optional LLM judge).

```text
cassette JSON
    │
    ▼
Cassette (Pydantic validation)
    │
    ├── analyze_cassette() ──► CaseInsights ──► show / insights / report
    ├── analyze_suite()    ──► SuiteInsights ──► list / report --all
    ├── diff_cassettes()   ──► CassetteDiff  ──► diff / pr-summary
    ├── render_html()      ──► standalone case HTML
    └── render_suite_html()──► standalone suite HTML
```

- `insights.py` owns all derived metrics and findings so CLI, reports, and the
  pytest summary agree.
- `diff.py` aligns steps by `(type, name)` and compares request fingerprints,
  payloads, metrics, and final output.
- `pr_summary.py` composes suite analysis and per-case diffs into Markdown.
- `report.py` renders the same insights into self-contained HTML.
- `watcher.py` re-runs analysis on file changes and prints only the warning
  delta.

## Key decisions

### pytest as the interface

A standalone CLI would require users to adopt a second test runner. A pytest
plugin runs in the workflow developers already have, gets fixtures, markers,
reporting, and CI integration for free. The CLI is for inspection, not running
tests.

### Positional replay

Matching steps by `(type, name)` alone would allow a changed execution order to
pass. Positional matching plus a request fingerprint catches reordering,
renamed tools, and changed prompts.

### Request hashing, not response hashing

Hashing the response would make replay useless for detecting model drift; the
point is to pin the response and verify the request. The final output is
compared separately by `assert_snapshot`.

### JSON cassettes

The format is optimized for code review. A database would improve query speed
but make cassettes opaque and add operational burden. v0.1 has no server.

### Strict mode by default

If an agent suddenly makes fewer calls, that is usually a regression (e.g., a
tool call was skipped). Failing is safer than passing. `--runlog-no-strict`
exists for intentional cases.

### Redaction before hashing

If secrets were redacted after hashing, the hash would leak information about
the secret and replay would be inconsistent. Redaction is part of the request
canonicalization.

## Failure modes

| Failure | Behavior |
|---|---|
| Cassette missing in replay | `CassetteNotFound`, test fails |
| Request changed | `ReplayMismatch` with step index |
| Step type/name changed | `ReplayMismatch` with expected vs actual |
| Fewer calls than recorded | `ReplayMismatch` on close (strict) |
| More calls than recorded | `ReplayMismatch` at the extra call |
| Final output changed | `AssertionError` with unified diff |
| Recorded step error replayed | `RecordedStepError` with the recorded message |
| Test fails during recording | Cassette is not written |
| Invalid cassette JSON | `CassetteError` including the file path |
| Unsafe case name | `CassetteError` / `RunlogError` |

## Extension points

- **Adapters** wrap SDK clients and call `Case.llm` / `Case.tool` with
  serialization hooks. They should not duplicate record/replay logic.
- **`serialize` / `deserialize` hooks** map SDK objects to JSON and back
  without changing the core.
- **`metadata`** on a cassette is free-form for future tooling.
- **`schema_version`** gates breaking format changes.
