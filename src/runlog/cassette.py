"""Cassette schema and serialization helpers.

A cassette is the recorded transcript of one agent case: the ordered LLM and
tool calls, their inputs and outputs, and the final result. Cassettes are
plain JSON so they can be reviewed, diffed, and committed next to tests.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from runlog.errors import CassetteError

SCHEMA_VERSION = 1
CASE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def validate_case_name(value: str) -> str:
    """Return a safe cassette name or raise ``ValueError``.

    Names become file names, so path separators and parent-directory segments
    are rejected rather than sanitized.
    """

    if not CASE_NAME_RE.fullmatch(value) or ".." in value:
        raise ValueError(
            f"invalid case name {value!r}: use 1-128 characters from "
            "[A-Za-z0-9._-], starting with a letter or digit, without '..'"
        )
    return value


def jsonable(value: Any) -> Any:
    """Recursively convert common Python objects into JSON-safe values.

    SDK response objects are handled through ``model_dump()`` / ``to_dict()``.
    Unknown objects fall back to ``str()`` so recording never crashes because
    of an exotic return type.
    """

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(item) for item in value]
    if hasattr(value, "model_dump"):
        return jsonable(value.model_dump())
    if hasattr(value, "to_dict"):
        return jsonable(value.to_dict())
    return str(value)


def hash_request(payload: Any) -> str:
    """Return a stable SHA-256 fingerprint for a request payload."""

    normalized = json.dumps(
        jsonable(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


class Usage(BaseModel):
    """Token usage and cost for a single step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)


class Step(BaseModel):
    """One recorded LLM call or tool call."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    type: Literal["llm", "tool"]
    name: str = Field(min_length=1)
    request_hash: str
    request: Any = None
    response: Any = None
    usage: Usage = Field(default_factory=Usage)
    duration_ms: float = Field(default=0.0, ge=0.0)
    error: str | None = None


class Metrics(BaseModel):
    """Aggregate metrics for a case."""

    model_config = ConfigDict(extra="forbid")

    duration_ms: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)


class Cassette(BaseModel):
    """The recorded transcript for a single agent case."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    case: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    git_sha: str | None = None
    input: Any = None
    output: Any = None
    steps: list[Step] = Field(default_factory=list)
    metrics: Metrics = Field(default_factory=Metrics)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("case")
    @classmethod
    def _validate_case(cls, value: str) -> str:
        return validate_case_name(value)

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, value: int) -> int:
        if value != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported cassette schema_version {value}; "
                f"this version of Runlog supports {SCHEMA_VERSION}"
            )
        return value

    def add_step(self, step: Step) -> Step:
        """Append a step, enforcing a contiguous zero-based index."""

        expected = len(self.steps)
        if step.index != expected:
            raise CassetteError(
                f"step index {step.index} does not follow the previous index "
                f"({expected - 1}); expected {expected}"
            )
        self.steps.append(step)
        return step

    def recompute_metrics(self, *, duration_ms: float | None = None) -> None:
        """Recompute aggregate cost and duration from recorded steps."""

        self.metrics = Metrics(
            duration_ms=(
                duration_ms
                if duration_ms is not None
                else sum(step.duration_ms for step in self.steps)
            ),
            cost_usd=sum(step.usage.cost_usd for step in self.steps),
        )

    def to_json(self) -> str:
        """Serialize the cassette as pretty-printed JSON."""

        return self.model_dump_json(indent=2)

    @classmethod
    def from_json(cls, data: str) -> Cassette:
        """Parse a cassette, wrapping validation errors in ``CassetteError``."""

        try:
            return cls.model_validate_json(data)
        except ValidationError as exc:
            raise CassetteError(f"invalid cassette: {exc}") from exc
