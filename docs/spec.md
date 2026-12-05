# Runlog specification (v0.1)

> **v0.2 update:** OpenAI and LangChain adapters now provide automatic
> instrumentation. See the [README](https://github.com/nischay-chauhan/runlog/blob/main/README.md)
> and the [OpenAI example](https://github.com/nischay-chauhan/runlog/tree/main/examples/openai_agent).
> The v0.1 scope below is kept as the original contract.

## Summary

Runlog is a pytest plugin for regression-testing AI agents. It records the LLM
and tool calls of an agent run into a JSON cassette, then replays those calls
deterministically in CI. Tests fail when the execution path or the final output
changes unexpectedly.

**One-line positioning:** _pytest for AI agents._

## Problem

Agent behavior is nondeterministic in ways ordinary unit tests do not handle:

- the same prompt produces different text;
- a model may choose a different tool or different arguments;
- prompt changes fix one case and regress another;
- reproducing a failure requires another paid API call;
- final-answer snapshots do not show where the run diverged.

Existing observability tools show traces, but they do not give developers a
fast, offline regression gate that lives next to their tests.

## Target user

A developer who already writes pytest tests for an agent and needs to:

1. reproduce a bad run without re-calling the model;
2. keep a small suite of cases that runs in CI;
3. review exactly what changed after a prompt or tool change;
4. commit cassettes alongside the code.

## v0.1 scope

### In scope

- A Python SDK for recording LLM and tool calls (`Case.llm`, `Case.tool`).
- A pytest fixture (`runlog`) and flags (`--runlog-record`, `--runlog-replay`,
  `--runlog-update`, `--runlog-dir`, `--runlog-no-strict`).
- Cassette schema v1 with atomic JSON storage.
- Request fingerprinting and strict replay validation.
- Final-output snapshots with unified diffs.
- Redaction of secret-looking keys and user-supplied regexes.
- CLI: `list`, `show`, `report`.
- A self-contained HTML report.
- Tests, CI, and contributor documentation.

### Out of scope for v0.1

- Automatic SDK instrumentation (OpenAI/LangChain adapters).
- Hosted service, accounts, multi-tenancy, billing.
- Web dashboard.
- TypeScript SDK.
- Distributed tracing or production observability.
- Semantic/LLM-judge scoring.
- Recording streaming token-by-token.

## User stories

1. **Reproduce a failure offline.** As a developer, I can re-run a failing case
   with no network access and see the exact recorded steps.
2. **Catch a regression.** As a reviewer, I can see that a prompt change altered
   a recorded request and made the test fail.
3. **Update intentionally.** As a developer, I can re-record a case with
   `--runlog-update` and review the cassette diff in the PR.
4. **Inspect a run.** As a developer, I can run `runlog show` to see steps,
   tokens, cost, and latency.
5. **Share evidence.** As a developer, I can attach a single HTML report to a
   CI run or an issue.

## Record/replay semantics

### Recording

For each `case.llm(...)` or `case.tool(...)` call:

1. Redact the request.
2. Compute `request_hash = sha256(canonical_json(request))`.
3. Execute the real callable.
4. Serialize the response to JSON-safe data.
5. Append a step with index, type, name, request, response, usage, and duration.
6. On successful context exit, compute metrics and atomically write the cassette.

If the test fails, the cassette is **not** written. This prevents a failed run
from poisoning future replays.

### Replaying

1. Load the cassette for the case.
2. For each call, take the next step by index.
3. Verify the step type and name.
4. Verify the request fingerprint.
5. Return the recorded response without executing the real callable.
6. On context exit, fail if the agent used fewer steps than recorded (strict
   mode), unless `strict = false`.

A mismatch is an error, not a skip. `--runlog-update` is the explicit way to
accept a new behavior.

### Updating

`--runlog-update` behaves like recording and replaces the cassette. The
intended workflow is: run update locally, review the cassette diff, commit it.

## Success metrics for v0.1

- 100% deterministic replay on the example suite.
- Recorder overhead p95 under 5 ms per step, excluding the real call.
- 3/3 seeded regressions caught (prompt, tool arguments, output shape).
- A new contributor can record and replay the example in under 5 minutes.
- `ruff`, `mypy --strict`, and the test suite pass in CI on Python 3.11–3.14.

## Demo script

1. Show the example agent test.
2. `pytest --runlog-record` — cassette appears.
3. `pytest --runlog-replay` — passes with the network callable rigged to fail.
4. Change one prompt string.
5. `pytest --runlog-replay` — fails with `request changed at step 0`.
6. `pytest --runlog-update` — cassette updates; review the JSON diff.
7. `runlog report` — open the HTML timeline.

## Risks and open questions

- **Adapters are the adoption cliff.** Manual `Case.llm` calls are acceptable
  for a demo but not for real agents. OpenAI/LangChain adapters are the next
  milestone.
- **Serialization of SDK objects.** Responses must be JSON-safe. A serializer
  hook exists, but adapters should own the mapping.
- **Streaming.** v0.1 records final responses, not token streams.
- **Cassette size.** Large tool outputs can bloat repositories. A size limit
  and external blob references may be needed later.
- **Semantic changes.** A text diff is correct but noisy. LLM-judge scoring is
  a v0.3+ feature, deliberately not in the critical path.
- **Name collision.** `runlog` is taken on PyPI; the distribution is
  `runlog-dev` and the import is `runlog`.
