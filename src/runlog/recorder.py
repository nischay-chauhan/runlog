"""Recording and replay primitives.

The public entry point is :class:`RunlogSession`, usually provided by the
``runlog`` pytest fixture. A session opens a named :class:`Case`, which records
LLM/tool calls or replays them from a cassette.
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Any, Literal, TypeVar, cast

from runlog.cassette import Cassette, Step, Usage, hash_request, jsonable, validate_case_name
from runlog.config import MODES, Mode
from runlog.errors import (
    CassetteError,
    ConfigError,
    RecordedStepError,
    ReplayMismatch,
    RunlogError,
)
from runlog.insights import CaseInsights, analyze_cassette
from runlog.judge import JudgeResult, judge_outputs
from runlog.pricing import ModelPricing, enrich_usage
from runlog.storage import CassetteStore

T = TypeVar("T")

DEFAULT_REDACT_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "password",
        "refresh_token",
        "secret",
        "token",
    }
)


def redact(value: Any, patterns: Sequence[re.Pattern[str]]) -> Any:
    """Redact secret-looking keys and user-supplied regex matches."""

    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_string = str(key)
            if key_string.lower() in DEFAULT_REDACT_KEYS:
                redacted[key_string] = "[REDACTED]"
            else:
                redacted[key_string] = redact(item, patterns)
        return redacted
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(item, patterns) for item in value]
    if isinstance(value, str):
        redacted_string = value
        for pattern in patterns:
            redacted_string = pattern.sub("[REDACTED]", redacted_string)
        return redacted_string
    return value


def format_diff(expected: Any, actual: Any, *, case: str) -> str:
    """Return a readable unified diff for a snapshot mismatch."""

    expected_json = json.dumps(jsonable(expected), indent=2, sort_keys=True, ensure_ascii=False)
    actual_json = json.dumps(jsonable(actual), indent=2, sort_keys=True, ensure_ascii=False)
    diff = "\n".join(
        difflib.unified_diff(
            expected_json.splitlines(),
            actual_json.splitlines(),
            fromfile=f"{case}:recorded",
            tofile=f"{case}:actual",
            lineterm="",
        )
    )
    return f"snapshot mismatch for case {case!r}\n\n{diff}"


def _format_request_diff(expected: Any, actual: Any, *, case: str, step_index: int) -> str:
    """Return a compact unified diff explaining why a step request changed."""

    expected_json = json.dumps(jsonable(expected), indent=2, sort_keys=True, ensure_ascii=False)
    actual_json = json.dumps(jsonable(actual), indent=2, sort_keys=True, ensure_ascii=False)
    lines = list(
        difflib.unified_diff(
            expected_json.splitlines(),
            actual_json.splitlines(),
            fromfile=f"{case}#{step_index}:recorded",
            tofile=f"{case}#{step_index}:actual",
            lineterm="",
        )
    )
    if not lines:
        return ""
    if len(lines) > 30:
        omitted = len(lines) - 30
        lines = [*lines[:30], f"... ({omitted} more diff lines omitted)"]
    return "\n".join(lines)


def _format_path(steps: Sequence[Step], *, limit: int = 8) -> str:
    """Render a compact step sequence like ``#0 llm:planner -> #1 tool:sql``."""

    if not steps:
        return "(no steps)"
    items = [f"#{step.index} {step.type}:{step.name}" for step in steps[:limit]]
    if len(steps) > limit:
        items.append(f"... (+{len(steps) - limit} more)")
    return " -> ".join(items)


@lru_cache(maxsize=8)
def _detect_git_sha(directory: str) -> str | None:
    """Best-effort short git SHA lookup for cassette provenance."""

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    sha = result.stdout.strip()
    return sha or None


@dataclass(frozen=True, slots=True)
class CaseRunRecord:
    """Telemetry captured when a case finishes in a session."""

    case: str
    mode: Mode
    ok: bool
    insights: CaseInsights | None = None
    error: str | None = None


class Case:
    """A single recorded or replayed agent case."""

    def __init__(
        self,
        cassette: Cassette,
        *,
        mode: Mode,
        store: CassetteStore,
        strict: bool = True,
        redact_patterns: Sequence[re.Pattern[str]] = (),
        pricing: Mapping[str, ModelPricing] | None = None,
        max_cassette_kb: int | None = None,
        warn_cassette_kb: int = 256,
        history_limit: int = 20,
    ) -> None:
        self.cassette = cassette
        self.mode = mode
        self.store = store
        self.strict = strict
        self._redact_patterns = tuple(redact_patterns)
        self._pricing = dict(pricing) if pricing else None
        self._max_cassette_kb = max_cassette_kb
        self._warn_cassette_kb = warn_cassette_kb
        self._history_limit = history_limit
        self._cursor = 0
        self._started = perf_counter()
        self._closed = False

    @property
    def name(self) -> str:
        """The case name."""

        return self.cassette.case

    def set_input(self, value: Any) -> None:
        """Record the case's initial input payload (redacted and JSON-safe)."""

        if self.mode in ("record", "update"):
            self.cassette.input = self._prepare(value)

    def insights(self) -> CaseInsights:
        """Return computed behavioral, cost, latency, and payload insights."""

        return analyze_cassette(
            self.cassette,
            warn_cassette_kb=self._warn_cassette_kb,
            pricing_overrides=self._pricing,
        )

    def llm(
        self,
        *,
        name: str,
        request: Any,
        call: Callable[[], T],
        usage: Usage | Callable[[T], Usage] | None = None,
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T:
        """Record or replay an LLM call.

        In record/update mode ``call`` is executed and its result is stored.
        In replay mode ``call`` is never executed; the recorded response is
        returned after the request fingerprint is verified.

        ``usage`` may be a fixed :class:`Usage` or a callable that derives usage
        from the result. ``deserialize`` converts the stored JSON response back
        into the object the caller expects; SDK adapters use it to rebuild
        response models during replay.
        """

        return self._call(
            "llm",
            name=name,
            request=request,
            call=call,
            usage=usage,
            serialize=serialize,
            deserialize=deserialize,
            capture_errors=capture_errors,
        )

    async def llm_async(
        self,
        *,
        name: str,
        request: Any,
        call: Callable[[], Awaitable[T]],
        usage: Usage | Callable[[T], Usage] | None = None,
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T:
        """Async variant of :meth:`llm`."""

        prepared_request, request_hash = self._prepare_request(request)
        if self.mode in ("record", "update"):
            started = perf_counter()
            try:
                result = await call()
            except Exception as exc:
                if not capture_errors:
                    raise
                self._record_error_step(
                    "llm",
                    name=name,
                    prepared_request=prepared_request,
                    request_hash=request_hash,
                    duration_ms=(perf_counter() - started) * 1000,
                    error=f"{type(exc).__name__}: {exc}",
                )
                raise
            self._record_step(
                "llm",
                name=name,
                prepared_request=prepared_request,
                request_hash=request_hash,
                result=result,
                duration_ms=(perf_counter() - started) * 1000,
                usage=usage,
                serialize=serialize,
            )
            return result
        return self._replay_step(
            kind="llm",
            name=name,
            prepared_request=prepared_request,
            request_hash=request_hash,
            deserialize=deserialize,
        )

    def tool(
        self,
        *,
        name: str,
        args: Any,
        call: Callable[[], T],
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T:
        """Record or replay a tool call."""

        return self._call(
            "tool",
            name=name,
            request=args,
            call=call,
            usage=None,
            serialize=serialize,
            deserialize=deserialize,
            capture_errors=capture_errors,
        )

    async def tool_async(
        self,
        *,
        name: str,
        args: Any,
        call: Callable[[], Awaitable[T]],
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T:
        """Async variant of :meth:`tool`."""

        prepared_request, request_hash = self._prepare_request(args)
        if self.mode in ("record", "update"):
            started = perf_counter()
            try:
                result = await call()
            except Exception as exc:
                if not capture_errors:
                    raise
                self._record_error_step(
                    "tool",
                    name=name,
                    prepared_request=prepared_request,
                    request_hash=request_hash,
                    duration_ms=(perf_counter() - started) * 1000,
                    error=f"{type(exc).__name__}: {exc}",
                )
                raise
            self._record_step(
                "tool",
                name=name,
                prepared_request=prepared_request,
                request_hash=request_hash,
                result=result,
                duration_ms=(perf_counter() - started) * 1000,
                usage=None,
                serialize=serialize,
            )
            return result
        return self._replay_step(
            kind="tool",
            name=name,
            prepared_request=prepared_request,
            request_hash=request_hash,
            deserialize=deserialize,
        )

    def _prepare(self, value: Any) -> Any:
        return jsonable(redact(value, self._redact_patterns))

    def _prepare_request(self, request: Any) -> tuple[Any, str]:
        if self._closed:
            raise RunlogError(f"case {self.name!r} is already closed")
        prepared_request = self._prepare(request)
        return prepared_request, hash_request(prepared_request)

    def _resolve_usage(self, usage: Usage | Callable[[T], Usage] | None, result: T) -> Usage:
        if usage is None:
            return Usage()
        if isinstance(usage, Usage):
            return usage
        return usage(result)

    def _record_step(
        self,
        kind: Literal["llm", "tool"],
        *,
        name: str,
        prepared_request: Any,
        request_hash: str,
        result: T,
        duration_ms: float,
        usage: Usage | Callable[[T], Usage] | None,
        serialize: Callable[[T], Any] | None,
    ) -> None:
        serialized = serialize(result) if serialize is not None else result
        prepared_response = self._prepare(serialized)
        resolved_usage = self._resolve_usage(usage, result)
        if kind == "llm":
            resolved_usage = enrich_usage(
                resolved_usage,
                request=prepared_request,
                response=prepared_response,
                overrides=self._pricing,
            )
        step = Step(
            index=len(self.cassette.steps),
            type=kind,
            name=name,
            request_hash=request_hash,
            request=prepared_request,
            response=prepared_response,
            usage=resolved_usage,
            duration_ms=duration_ms,
        )
        self.cassette.add_step(step)

    def _record_error_step(
        self,
        kind: Literal["llm", "tool"],
        *,
        name: str,
        prepared_request: Any,
        request_hash: str,
        duration_ms: float,
        error: str,
    ) -> None:
        step = Step(
            index=len(self.cassette.steps),
            type=kind,
            name=name,
            request_hash=request_hash,
            request=prepared_request,
            response=None,
            usage=Usage(),
            duration_ms=duration_ms,
            error=error,
        )
        self.cassette.add_step(step)

    def _call(
        self,
        kind: Literal["llm", "tool"],
        *,
        name: str,
        request: Any,
        call: Callable[[], T],
        usage: Usage | Callable[[T], Usage] | None,
        serialize: Callable[[T], Any] | None,
        deserialize: Callable[[Any], T] | None,
        capture_errors: bool = False,
    ) -> T:
        prepared_request, request_hash = self._prepare_request(request)

        if self.mode in ("record", "update"):
            started = perf_counter()
            try:
                result = call()
            except Exception as exc:
                if not capture_errors:
                    raise
                self._record_error_step(
                    kind,
                    name=name,
                    prepared_request=prepared_request,
                    request_hash=request_hash,
                    duration_ms=(perf_counter() - started) * 1000,
                    error=f"{type(exc).__name__}: {exc}",
                )
                raise
            self._record_step(
                kind,
                name=name,
                prepared_request=prepared_request,
                request_hash=request_hash,
                result=result,
                duration_ms=(perf_counter() - started) * 1000,
                usage=usage,
                serialize=serialize,
            )
            return result

        return self._replay_step(
            kind=kind,
            name=name,
            prepared_request=prepared_request,
            request_hash=request_hash,
            deserialize=deserialize,
        )

    def _replay_step(
        self,
        *,
        kind: Literal["llm", "tool"],
        name: str,
        prepared_request: Any,
        request_hash: str,
        deserialize: Callable[[Any], T] | None,
    ) -> T:
        step = self._next_step(
            kind=kind,
            name=name,
            prepared_request=prepared_request,
            request_hash=request_hash,
        )
        if step.error is not None:
            raise RecordedStepError(step.error)
        if deserialize is not None:
            return deserialize(step.response)
        return cast(T, step.response)

    def _next_step(
        self,
        *,
        kind: str,
        name: str,
        prepared_request: Any,
        request_hash: str,
    ) -> Step:
        index = self._cursor
        if index >= len(self.cassette.steps):
            recorded_path = _format_path(self.cassette.steps)
            raise ReplayMismatch(
                f"case {self.name!r}: expected {kind} {name!r} at step {index}, "
                f"but the cassette only has {len(self.cassette.steps)} steps.\n"
                f"Recorded path: {recorded_path}\n"
                f"Extra call:    #{index} {kind}:{name}\n"
                "Re-record with --runlog-update."
            )
        step = self.cassette.steps[index]
        if step.type != kind or step.name != name:
            recorded_path = _format_path(self.cassette.steps)
            replayed_prefix = _format_path(self.cassette.steps[:index])
            actual_trace = (
                f"{replayed_prefix} -> #{index} {kind}:{name} (diverged)"
                if index > 0
                else f"#{index} {kind}:{name} (diverged)"
            )
            raise ReplayMismatch(
                f"case {self.name!r}: expected {step.type} {step.name!r} at step "
                f"{index}, got {kind} {name!r}.\n"
                f"Recorded path: {recorded_path}\n"
                f"Actual path:   {actual_trace}\n"
                "Re-record with --runlog-update."
            )
        if step.request_hash != request_hash:
            diff = _format_request_diff(
                step.request,
                prepared_request,
                case=self.name,
                step_index=index,
            )
            diff_block = f"\n\n{diff}\n" if diff else ""
            raise ReplayMismatch(
                f"case {self.name!r}: request changed at step {index} "
                f"({kind} {name!r}).{diff_block}\n"
                "Re-record with --runlog-update."
            )
        self._cursor += 1
        return step

    def _save_cassette(self) -> None:
        if self._max_cassette_kb is not None:
            size_bytes = len(self.cassette.to_json().encode("utf-8"))
            limit_bytes = self._max_cassette_kb * 1024
            if size_bytes > limit_bytes:
                insights = self.insights()
                largest = insights.largest_step
                largest_note = (
                    f" Largest step: #{largest.index} {largest.name!r} "
                    f"({largest.total_bytes / 1024:.1f} KB)."
                    if largest is not None
                    else ""
                )
                raise CassetteError(
                    f"case {self.name!r}: cassette size {size_bytes / 1024:.1f} KB exceeds "
                    f"max-cassette-kb={self._max_cassette_kb} KB.{largest_note}"
                )
        self.store.save(self.cassette)

    def assert_snapshot(self, actual: Any) -> None:
        """Compare the agent result with the recorded snapshot."""

        prepared = self._prepare(actual)
        if self.mode in ("record", "update"):
            self.cassette.output = prepared
            self._save_cassette()
            return

        expected = self.cassette.output
        if prepared != expected:
            raise AssertionError(format_diff(expected, prepared, case=self.name))

    def assert_semantic_snapshot(
        self,
        actual: Any,
        *,
        model: str = "gpt-4o-mini",
        threshold: float = 0.8,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> JudgeResult | None:
        """Compare the agent result semantically against the recorded snapshot."""

        prepared = self._prepare(actual)
        if self.mode in ("record", "update"):
            self.cassette.output = prepared
            self._save_cassette()
            return None

        result = judge_outputs(
            self.cassette.output,
            prepared,
            model=model,
            api_key=api_key,
            threshold=threshold,
            base_url=base_url,
        )
        if not result.equivalent:
            raise AssertionError(
                f"semantic snapshot mismatch for case {self.name!r} "
                f"(score={result.score:.2f} < {threshold}): {result.reasoning}"
            )
        return result

    def close(self) -> None:
        """Finalize the case, saving it in record/update mode."""

        if self._closed:
            return
        self._closed = True

        if self.mode in ("record", "update"):
            self.cassette.recompute_metrics(duration_ms=(perf_counter() - self._started) * 1000)
            self._save_cassette()
            if self._history_limit > 0:
                self.store.history_store().record(self.cassette, limit=self._history_limit)
            return

        if self.strict and self._cursor != len(self.cassette.steps):
            unused = _format_path(self.cassette.steps[self._cursor :])
            raise ReplayMismatch(
                f"case {self.name!r}: replayed {self._cursor} of "
                f"{len(self.cassette.steps)} recorded steps; the agent made fewer "
                "calls than recorded. Use strict = false to allow this.\n"
                f"Unreached steps: {unused}"
            )


class RunlogSession:
    """State shared by all cases in a test session."""

    def __init__(
        self,
        store: CassetteStore,
        mode: Mode = "off",
        *,
        strict: bool = True,
        redact: Sequence[str] = (),
        pricing: Mapping[str, ModelPricing] | None = None,
        max_cassette_kb: int | None = None,
        warn_cassette_kb: int = 256,
        history_limit: int = 20,
        capture_git_sha: bool = True,
    ) -> None:
        if mode not in MODES:
            raise ConfigError(f"mode must be one of {MODES}, got {mode!r}")
        self.store = store
        self.mode = mode
        self.strict = strict
        self._pricing = dict(pricing) if pricing else None
        self._max_cassette_kb = max_cassette_kb
        self._warn_cassette_kb = warn_cassette_kb
        self._history_limit = history_limit
        self._capture_git_sha = capture_git_sha
        try:
            self._redact_patterns = tuple(re.compile(pattern) for pattern in redact)
        except re.error as exc:
            raise ConfigError(f"invalid redact regex: {exc}") from exc
        self._last_case: Case | None = None
        self.records: list[CaseRunRecord] = []

    @contextmanager
    def case(self, name: str, *, input: Any = None) -> Iterator[Case]:
        """Open a case for recording or replay."""

        if self.mode == "off":
            raise RunlogError(
                "Runlog is disabled. Pass --runlog-record, --runlog-replay, or "
                "--runlog-update (or set RUNLOG_MODE)."
            )
        try:
            validate_case_name(name)
        except ValueError as exc:
            raise RunlogError(str(exc)) from exc

        if self.mode == "replay":
            cassette = self.store.load(name)
        else:
            git_sha = _detect_git_sha(str(Path.cwd())) if self._capture_git_sha else None
            cassette = Cassette(case=name, git_sha=git_sha)

        case = Case(
            cassette,
            mode=self.mode,
            store=self.store,
            strict=self.strict,
            redact_patterns=self._redact_patterns,
            pricing=self._pricing,
            max_cassette_kb=self._max_cassette_kb,
            warn_cassette_kb=self._warn_cassette_kb,
            history_limit=self._history_limit,
        )
        if input is not None and self.mode in ("record", "update"):
            case.set_input(input)
        self._last_case = case
        try:
            yield case
        except Exception as exc:
            self.records.append(CaseRunRecord(case=name, mode=self.mode, ok=False, error=str(exc)))
            raise
        else:
            try:
                case.close()
            except Exception as exc:
                self.records.append(
                    CaseRunRecord(case=name, mode=self.mode, ok=False, error=str(exc))
                )
                raise
            self.records.append(
                CaseRunRecord(
                    case=name,
                    mode=self.mode,
                    ok=True,
                    insights=case.insights(),
                )
            )

    def assert_snapshot(self, actual: Any) -> None:
        """Compare the last case's result with its recorded snapshot."""

        if self._last_case is None:
            raise RunlogError("assert_snapshot() must be called after a runlog.case(...) block")
        self._last_case.assert_snapshot(actual)

    def assert_semantic_snapshot(
        self,
        actual: Any,
        *,
        model: str = "gpt-4o-mini",
        threshold: float = 0.8,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> JudgeResult | None:
        """Compare the last case's result semantically against its recorded snapshot."""

        if self._last_case is None:
            raise RunlogError(
                "assert_semantic_snapshot() must be called after a runlog.case(...) block"
            )
        return self._last_case.assert_semantic_snapshot(
            actual,
            model=model,
            threshold=threshold,
            api_key=api_key,
            base_url=base_url,
        )
