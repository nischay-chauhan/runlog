"""Recording and replay primitives.

The public entry point is :class:`RunlogSession`, usually provided by the
``runlog`` pytest fixture. A session opens a named :class:`Case`, which records
LLM/tool calls or replays them from a cassette.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from time import perf_counter
from typing import Any, Literal, TypeVar, cast

from runlog.cassette import Cassette, Step, Usage, hash_request, jsonable, validate_case_name
from runlog.config import MODES, Mode
from runlog.errors import ConfigError, ReplayMismatch, RunlogError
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
    ) -> None:
        self.cassette = cassette
        self.mode = mode
        self.store = store
        self.strict = strict
        self._redact_patterns = tuple(redact_patterns)
        self._cursor = 0
        self._started = perf_counter()
        self._closed = False

    @property
    def name(self) -> str:
        """The case name."""

        return self.cassette.case

    def llm(
        self,
        *,
        name: str,
        request: Any,
        call: Callable[[], T],
        usage: Usage | None = None,
        serialize: Callable[[Any], Any] | None = None,
    ) -> T:
        """Record or replay an LLM call.

        In record/update mode ``call`` is executed and its result is stored.
        In replay mode ``call`` is never executed; the recorded response is
        returned after the request fingerprint is verified.
        """

        return self._call(
            "llm",
            name=name,
            request=request,
            call=call,
            usage=usage,
            serialize=serialize,
        )

    def tool(
        self,
        *,
        name: str,
        args: Any,
        call: Callable[[], T],
        serialize: Callable[[Any], Any] | None = None,
    ) -> T:
        """Record or replay a tool call."""

        return self._call(
            "tool",
            name=name,
            request=args,
            call=call,
            usage=None,
            serialize=serialize,
        )

    def _prepare(self, value: Any) -> Any:
        return jsonable(redact(value, self._redact_patterns))

    def _call(
        self,
        kind: Literal["llm", "tool"],
        *,
        name: str,
        request: Any,
        call: Callable[[], T],
        usage: Usage | None,
        serialize: Callable[[Any], Any] | None,
    ) -> T:
        if self._closed:
            raise RunlogError(f"case {self.name!r} is already closed")

        prepared_request = self._prepare(request)
        request_hash = hash_request(prepared_request)

        if self.mode in ("record", "update"):
            started = perf_counter()
            result = call()
            duration_ms = (perf_counter() - started) * 1000
            serialized = serialize(result) if serialize is not None else result
            step = Step(
                index=len(self.cassette.steps),
                type=kind,
                name=name,
                request_hash=request_hash,
                request=prepared_request,
                response=self._prepare(serialized),
                usage=usage or Usage(),
                duration_ms=duration_ms,
            )
            self.cassette.add_step(step)
            return result

        step = self._next_step(kind=kind, name=name, request_hash=request_hash)
        return cast(T, step.response)

    def _next_step(self, *, kind: str, name: str, request_hash: str) -> Step:
        index = self._cursor
        if index >= len(self.cassette.steps):
            raise ReplayMismatch(
                f"case {self.name!r}: expected {kind} {name!r} at step {index}, "
                f"but the cassette only has {len(self.cassette.steps)} steps. "
                "Re-record with --runlog-update."
            )
        step = self.cassette.steps[index]
        if step.type != kind or step.name != name:
            raise ReplayMismatch(
                f"case {self.name!r}: expected {step.type} {step.name!r} at step "
                f"{index}, got {kind} {name!r}. Re-record with --runlog-update."
            )
        if step.request_hash != request_hash:
            raise ReplayMismatch(
                f"case {self.name!r}: request changed at step {index} "
                f"({kind} {name!r}). Re-record with --runlog-update."
            )
        self._cursor += 1
        return step

    def assert_snapshot(self, actual: Any) -> None:
        """Compare the agent result with the recorded snapshot."""

        prepared = self._prepare(actual)
        if self.mode in ("record", "update"):
            self.cassette.output = prepared
            self.store.save(self.cassette)
            return

        expected = self.cassette.output
        if prepared != expected:
            raise AssertionError(format_diff(expected, prepared, case=self.name))

    def close(self) -> None:
        """Finalize the case, saving it in record/update mode."""

        if self._closed:
            return
        self._closed = True

        if self.mode in ("record", "update"):
            self.cassette.recompute_metrics(duration_ms=(perf_counter() - self._started) * 1000)
            self.store.save(self.cassette)
            return

        if self.strict and self._cursor != len(self.cassette.steps):
            raise ReplayMismatch(
                f"case {self.name!r}: replayed {self._cursor} of "
                f"{len(self.cassette.steps)} recorded steps; the agent made fewer "
                "calls than recorded. Use strict = false to allow this."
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
    ) -> None:
        if mode not in MODES:
            raise ConfigError(f"mode must be one of {MODES}, got {mode!r}")
        self.store = store
        self.mode = mode
        self.strict = strict
        try:
            self._redact_patterns = tuple(re.compile(pattern) for pattern in redact)
        except re.error as exc:
            raise ConfigError(f"invalid redact regex: {exc}") from exc
        self._last_case: Case | None = None

    @contextmanager
    def case(self, name: str) -> Iterator[Case]:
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

        cassette = self.store.load(name) if self.mode == "replay" else Cassette(case=name)
        case = Case(
            cassette,
            mode=self.mode,
            store=self.store,
            strict=self.strict,
            redact_patterns=self._redact_patterns,
        )
        self._last_case = case
        try:
            yield case
        except Exception:
            raise
        else:
            case.close()

    def assert_snapshot(self, actual: Any) -> None:
        """Compare the last case's result with its recorded snapshot."""

        if self._last_case is None:
            raise RunlogError("assert_snapshot() must be called after a runlog.case(...) block")
        self._last_case.assert_snapshot(actual)
