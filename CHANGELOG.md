# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Anthropic, Google Gemini, OpenAI Agents SDK, LiteLLM, and `httpx`/`requests`
  adapters, plus a callable `instrument_tool` wrapper.
- `instrument()` auto-dispatcher that selects an adapter from the target's
  shape.
- `runlog diff`, `insights`, `history`, `judge`, `watch`, `pr-summary`, and
  `init` commands.
- Offline model pricing, cassette size guards, semantic snapshot assertions,
  versioned run history, richer HTML reports, and a GitHub Action with PR
  summary comments.
- ["Instrument your agent in 10 minutes"](docs/instrumentation.md) guide.

## [0.2.0] - 2026-11-30

### Added

- OpenAI adapter for Chat Completions and Responses API calls, sync and async,
  with lazy reconstruction of SDK response objects during replay.
- LangChain adapter for chat model `invoke` and `ainvoke`, including stable
  request fingerprints that ignore callback handlers.
- Async record/replay primitives: `Case.llm_async` and `Case.tool_async`.
- `deserialize` hook on `Case.llm` and `Case.tool` to rebuild SDK objects.
- Usage can be derived from the response with a callable.
- Offline OpenAI adapter example with a committed cassette.
- SDK compatibility tests and a CI job that installs the optional extras and
  enforces the coverage gate.

### Changed

- HTML report columns now wrap long JSON payloads instead of pushing the
  response column off-screen.

## [0.1.0] - 2026-11-29

### Added

- Versioned cassette schema with atomic JSON storage.
- Record and replay of LLM and tool calls through `Case.llm` and `Case.tool`.
- Request fingerprinting and strict replay validation.
- Final-output snapshots with unified diffs.
- Secret redaction by key name and user-supplied regex.
- pytest plugin with the `runlog` fixture and `--runlog-record`,
  `--runlog-replay`, `--runlog-update`, `--runlog-dir`, and
  `--runlog-no-strict` options.
- CLI commands: `runlog list`, `runlog show`, `runlog report`.
- Self-contained HTML report.
- Runnable SQL agent example with a committed cassette.
- Unit and integration tests, ruff, mypy, and GitHub Actions CI.

[Unreleased]: https://github.com/nischay-chauhan/runlog/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/nischay-chauhan/runlog/releases/tag/v0.2.0
[0.1.0]: https://github.com/nischay-chauhan/runlog/releases/tag/v0.1.0
