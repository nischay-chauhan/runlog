# Roadmap

## v0.1 — Foundation

- [x] Cassette schema v1 + atomic JSON storage
- [x] Record/replay of LLM and tool calls
- [x] Request fingerprints and strict replay checks
- [x] Snapshot assertions with unified diffs
- [x] Redaction by key and regex
- [x] pytest plugin and `runlog` fixture
- [x] CLI: `list`, `show`, `report`
- [x] Self-contained HTML report
- [x] Unit/integration tests, ruff, mypy, CI

## v0.2 — Make it usable on a real agent (shipped)

- [x] OpenAI adapter (Chat Completions + Responses API)
- [x] LangChain adapter (chat models, sync and async)
- [x] Async record/replay and SDK-object reconstruction
- [x] Offline adapter demo with a committed cassette
- [x] `runlog diff CASE_A CASE_B` for two cassettes (text, Markdown, JSON)
- [x] Cassette size guard (`warn-cassette-kb` / `max-cassette-kb`) and clear error for oversized payloads
- [x] Behavioral & cost insights engine (`runlog insights`, context bloat attribution, loop detection, offline cost estimation, suite HTML report)
- [x] GitHub Action with a PR summary comment (`action.yml` + `runlog pr-summary`)
- [x] Docs: ["Instrument your agent in 10 minutes"](instrumentation.md)
- [x] Comprehensive capabilities, CLI, configuration, and Python API reference, plus a MkDocs documentation site
- [ ] PyPI release (`runlog-dev`) and pytest plugin listing

**Exit criteria:** a developer can add Runlog to an existing OpenAI/LangChain
agent without writing manual `Case.llm` calls, and CI catches a seeded
regression.

## v0.3 — Evidence and adoption

- [ ] Benchmark: recorder overhead, replay determinism, regressions caught
- [ ] Three public example agents (SQL, support, coding)
- [x] Optional LLM-judge scoring for semantic output changes (`assert_semantic_snapshot` + `runlog judge`)
- [x] Run history: keep multiple cassettes per case and diff them (`runlog history`)
- [x] `runlog report --all` for a CI artifact
- [ ] TypeScript SDK (if there is demand)

**Exit criteria:** 10 external repositories use the plugin; at least one
contribution from outside the project.

## v1.0 — Stable contract

- [ ] Freeze cassette schema v1 with a compatibility policy
- [ ] Stable public Python API
- [ ] Documented performance envelope
- [ ] Security review of redaction and path handling
- [ ] Release automation with PyPI trusted publishing

## Explicit non-goals

- A hosted observability platform.
- Production tracing or APM.
- A general-purpose eval framework with datasets, annotators, and leaderboards.
- Replacing pytest with a bespoke runner.
- Recording every token of a stream in v1.

## Guiding metric

**A regression that would have shipped should fail in CI, offline, in under a
minute.**
