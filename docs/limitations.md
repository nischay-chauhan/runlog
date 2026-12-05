# Limitations

Runlog is intentionally small and local-first. This page lists the current
boundaries so you can choose the right tool and avoid surprises. None of these
are hidden behind a hosted service; they are properties of the current alpha.

## Recording surface

### Streaming is not recorded

OpenAI, Anthropic, Gemini, LangChain, LiteLLM, and HTTP streaming responses are
not captured token by token. Use a non-streaming call in regression tests. If
streaming behavior itself is the thing under test, keep that test outside Runlog
or record the final assembled response with `case.llm()`.

### Adapters cover specific methods

Adapters wrap only the methods documented in [Instrumentation](capabilities.md#3-instrumentation-adapters):

- OpenAI: `chat.completions.create`, `responses.create`
- Anthropic: `messages.create`
- Gemini: `models.generate_content`, `aio.models.generate_content`
- LangChain: `invoke`, `ainvoke`
- OpenAI Agents: `Runner.run`, `Runner.run_sync`, agent model/tools/handoffs
- LiteLLM: `completion`, `acompletion`
- HTTP: `request` and the common verb helpers

Embeddings, image generation, audio, files, fine-tuning, and other SDK
namespaces are delegated to the wrapped client but are **not** recorded. Use
`case.llm()` or `case.tool()` explicitly for those.

### LangChain specifics

- `batch` and `stream` are not instrumented.
- Wrap the model **after** `bind_tools()` or `with_structured_output()`.
- Callback handlers are excluded from the request fingerprint. Other runtime
  objects may serialize via `str()` and include unstable representations.

### OpenAI Agents SDK specifics

- `Runner.run_streamed` is not wrapped.
- `instrument_agent()` mutates the agent in place (model, tools, and handoff
  targets). Create and instrument it inside the case block.
- The runner adapter records model responses and tool invocations; provider
  internals outside those hooks are not recorded.

### HTTP replay is lightweight

`ReplayedHTTPResponse` provides `status_code`, `headers`, `text`, `content`,
`url`, `json()`, and `raise_for_status()`. It is not a full
`requests.Response` or `httpx.Response`. Code that relies on streaming,
cookies, redirect history, connection metadata, or SDK-specific extensions may
need a custom adapter via `case.tool()`.

## Determinism

### Request payloads must be stable

Replay compares request fingerprints. Any nondeterminism in the request changes
the hash:

- timestamps and dates;
- random UUIDs and request IDs;
- unordered sets (iteration order is not guaranteed);
- generated nonces;
- environment-dependent fields;
- floating-point values that vary by platform.

Make inputs deterministic, inject clocks/IDs, or keep unstable fields out of the
recorded request and put them in `metadata` instead.

### Redaction must match

Redaction runs before hashing. If recording used a regex that replay does not
have, the request hash differs and replay fails. Keep `[tool.runlog].redact` in
`pyproject.toml` so every environment applies the same rules.

### Serialization can be lossy

Unknown objects become `str()`. Sets and tuples become lists. Pydantic models
use `model_dump()`, and objects with `to_dict()` use that. If exact Python types
matter, provide explicit `serialize` and `deserialize` hooks.

## Replay behavior

### SDK extras affect return types

Replay returns SDK objects only when the matching optional dependency is
installed:

| Extra absent | Replay returns |
|---|---|
| `openai` | Recorded dictionary |
| `anthropic` | Recorded dictionary |
| `gemini` | Recorded dictionary |
| `langchain` | Recorded dictionary |
| `openai-agents` | Recorded dictionary |
| `litellm` | Recorded dictionary |

Install the extra in CI if tests assert on SDK types. Otherwise, assert on the
JSON shape.

### Positional matching requires the same path

Replay expects the same sequence of `(type, name)` calls. If the agent takes a
different branch, you get a `ReplayMismatch` even if the new path is valid. That
is deliberate: changing behavior should be an explicit update. Re-record with
`--runlog-update` when the new path is intentional.

### Strict mode only checks fewer steps

At context exit, strict mode fails if the agent used fewer steps than recorded.
Extra calls always fail immediately. `--runlog-no-strict` disables the
fewer-steps check, not the extra-call check.

## Snapshots and judging

### Exact snapshots compare redacted JSON

`assert_snapshot()` compares JSON-safe, redacted values. It does not compare
object identity, custom `__eq__` semantics, or Python types that serialization
flattens. Use a custom assertion if those matter.

### A `None` output is ambiguous

The schema uses `null` for both "no snapshot recorded" and "the snapshot is
`None`". The `missing_snapshot` insight reports a case whose output is `None`,
even if `assert_snapshot(None)` was intentional. Assert on a non-null wrapper
value if you need to distinguish them.

### The LLM judge is online and non-deterministic

`assert_semantic_snapshot()` and `runlog judge` call an OpenAI model. They need
the `openai` extra, credentials, and network access. The judge's own output can
vary between runs, so a semantic test is less deterministic than cassette
replay. Use a conservative threshold and keep exact snapshots for critical
facts.

The judge is not a general evaluation platform: there are no datasets,
annotators, leaderboards, or multi-model consensus.

### Recording failures and snapshot saves

If the test body raises inside `runlog.case(...)`, the cassette is not written.
However, `assert_snapshot()` and `assert_semantic_snapshot()` save the output
immediately when called in record/update mode. If you call them inside the block
and the test fails afterward, the snapshot may already be on disk.

## Scale and storage

### Cassettes are plain JSON

There is no compression, external blob store, or database. Large tool responses
make cassettes slow to review and slow to check out. Use
`warn-cassette-kb`/`max-cassette-kb`, keep responses small, or store large
payloads outside the cassette and record a reference.

### History is unbounded until pruned

`history-limit` prunes per case on each record/update. History lives under the
cassette directory and is plain JSON too. Decide whether to commit, ignore, or
prune it. `0` disables history.

### Suite analysis loads every cassette

`runlog list`, `runlog insights`, `runlog report --all`, and `runlog pr-summary`
read all top-level cassette files. Very large suites will take proportionally
longer and use more memory. This is fine for hundreds of cases, not designed for
millions.

## CLI and CI

### Diff exit codes ignore metric-only changes

`runlog diff --exit-code` exits 1 when a step request/response or the final
output changed. A change only in token counts, cost, or duration is reported but
does not fail the command. Parse `--format json` and inspect `deltas` if you
need metric gates.

### PR summaries compare top-level files

`runlog pr-summary` reads top-level `*.json` files in the cassette directory.
Nested files are ignored. Invalid files are skipped. Case names are the keys, so
two files with the same case name collapse to one.

### Base refs must exist locally

`--base-ref` uses `git ls-tree` and `git show`. In CI, fetch enough history
(`fetch-depth: 0`) or use `--base-dir`. A missing ref produces an empty base
suite, which makes every case look added rather than failing loudly.

### Action comments require a pull request

The composite Action posts or updates a PR comment only for `pull_request`
events. On other events it still writes the summary to the job step summary. It
needs `pull-requests: write` permission and a token that can comment.

### Reports are local artifacts

HTML reports are self-contained but are not published anywhere. This repository
gitignores `*-report.html`. Upload them as CI artifacts or attach them to a
release/issue if you want to share them.

## Security

Redaction is best-effort, not a guarantee. It catches known key names and
configured regexes, not arbitrary PII or secrets in unexpected formats. Cassettes
can contain prompts, tool outputs, and customer data. Review them before
committing, add project-specific regexes, and never commit real credentials.

Runlog does not encrypt cassettes; filesystem and repository access controls are
your boundary.

## Platform and status

- Python 3.11–3.14, pytest 8+.
- Distribution name is `runlog-dev`; import name is `runlog`.
- Runlog is not on PyPI yet. Install from git or a source checkout.
- No TypeScript SDK.
- No hosted dashboard, production tracing, APM, or multi-tenant service.
- No general-purpose eval dataset platform.
- No streaming token recording.
- The public API is alpha and may change before 1.0.
- The cassette schema v1 is the compatibility contract; unknown fields and
  unknown schema versions are rejected.

## Known quirks

- `runlog show` accepts a case name only; `runlog diff` accepts case names or
  file paths.
- `runlog history --diff` prints text and ignores `--json`.
- `runlog init` does not edit an existing `[tool.runlog]` section; it only adds
  one when missing.
- `runlog report` writes relative to the current working directory unless
  `--out` is absolute.
- The pytest `runlog summary` counts case blocks that completed, not the final
  pytest outcome. A failed snapshot assertion outside the block is still a test
  failure, but the case count may show the case as passed.
- Model pricing is approximate published list pricing, not a billing system.
  Unknown models cost 0 until you add an override.
- `runlog pr-summary` classifies cases by name; renaming a case appears as one
  removal plus one addition.
