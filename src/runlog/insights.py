"""Behavioral, cost, latency, and payload insights for Runlog cassettes.

Every analysis runs locally and deterministically on saved cassettes without
making network calls.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from runlog.cassette import Cassette, jsonable
from runlog.pricing import ModelPricing, enrich_usage, extract_model_name

Severity = Literal["warning", "info"]


@dataclass(frozen=True, slots=True)
class InsightFinding:
    """One actionable diagnostic finding for a recorded run."""

    severity: Severity
    code: str
    title: str
    detail: str
    step_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class StepInsight:
    """Computed telemetry and behavioral signals for a single step."""

    index: int
    type: Literal["llm", "tool"]
    name: str
    model: str | None
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_estimated: bool
    duration_ms: float
    duration_pct: float
    request_bytes: int
    response_bytes: int
    total_bytes: int
    redactions: int
    duplicate_of: int | None = None
    context_delta_tokens: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CaseInsights:
    """Aggregated metrics and behavioral insights for a single cassette."""

    case: str
    steps_total: int
    llm_steps: int
    tool_steps: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    recorded_cost_usd: float
    estimated_cost_usd: float
    cost_is_estimated: bool
    total_duration_ms: float
    llm_duration_ms: float
    tool_duration_ms: float
    overhead_duration_ms: float
    payload_bytes: int
    redactions_count: int
    models_used: tuple[str, ...]
    tools_used: dict[str, int]
    context_growth_factor: float | None
    steps: tuple[StepInsight, ...]
    findings: tuple[InsightFinding, ...] = field(default_factory=tuple)

    @property
    def effective_cost_usd(self) -> float:
        return self.estimated_cost_usd if self.cost_is_estimated else self.recorded_cost_usd

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == "warning")

    @property
    def slowest_step(self) -> StepInsight | None:
        if not self.steps:
            return None
        return max(self.steps, key=lambda s: s.duration_ms)

    @property
    def largest_step(self) -> StepInsight | None:
        if not self.steps:
            return None
        return max(self.steps, key=lambda s: s.total_bytes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case": self.case,
            "steps_total": self.steps_total,
            "llm_steps": self.llm_steps,
            "tool_steps": self.tool_steps,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens,
            "recorded_cost_usd": self.recorded_cost_usd,
            "estimated_cost_usd": self.estimated_cost_usd,
            "effective_cost_usd": self.effective_cost_usd,
            "cost_is_estimated": self.cost_is_estimated,
            "total_duration_ms": self.total_duration_ms,
            "llm_duration_ms": self.llm_duration_ms,
            "tool_duration_ms": self.tool_duration_ms,
            "overhead_duration_ms": self.overhead_duration_ms,
            "payload_bytes": self.payload_bytes,
            "redactions_count": self.redactions_count,
            "models_used": list(self.models_used),
            "tools_used": dict(self.tools_used),
            "context_growth_factor": self.context_growth_factor,
            "warning_count": self.warning_count,
            "steps": [step.to_dict() for step in self.steps],
            "findings": [finding.to_dict() for finding in self.findings],
        }


@dataclass(frozen=True, slots=True)
class ToolStats:
    """Suite-wide aggregate statistics for one tool."""

    name: str
    calls: int
    total_duration_ms: float
    avg_duration_ms: float
    total_response_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SuiteInsights:
    """Cross-cassette insights for an entire test suite."""

    cases_count: int
    total_steps: int
    total_llm_steps: int
    total_tool_steps: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    total_cost_usd: float
    total_duration_ms: float
    total_payload_bytes: int
    total_warnings: int
    cases: tuple[CaseInsights, ...]
    tools: tuple[ToolStats, ...]
    models_used: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cases_count": self.cases_count,
            "total_steps": self.total_steps,
            "total_llm_steps": self.total_llm_steps,
            "total_tool_steps": self.total_tool_steps,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens,
            "total_cost_usd": self.total_cost_usd,
            "total_duration_ms": self.total_duration_ms,
            "total_payload_bytes": self.total_payload_bytes,
            "total_warnings": self.total_warnings,
            "models_used": list(self.models_used),
            "tools": [tool.to_dict() for tool in self.tools],
            "cases": [case.to_dict() for case in self.cases],
        }


def _json_bytes(value: Any) -> int:
    if value is None:
        return 0
    encoded = json.dumps(jsonable(value), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return len(encoded)


def _count_redactions(value: Any) -> int:
    if isinstance(value, str):
        return value.count("[REDACTED]")
    if isinstance(value, Mapping):
        return sum(_count_redactions(item) for item in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return sum(_count_redactions(item) for item in value)
    return 0


def _extract_finish_reason(response: Any) -> str | None:
    if not isinstance(response, Mapping):
        return None
    # OpenAI Chat Completions
    choices = response.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], Mapping):
        reason = choices[0].get("finish_reason")
        if isinstance(reason, str) and reason:
            return reason
    # Anthropic Messages
    stop_reason = response.get("stop_reason")
    if isinstance(stop_reason, str) and stop_reason:
        return stop_reason
    # Google Gemini
    candidates = response.get("candidates")
    if isinstance(candidates, list) and candidates and isinstance(candidates[0], Mapping):
        reason = candidates[0].get("finish_reason")
        if isinstance(reason, str) and reason:
            return reason
    # OpenAI Responses API
    status = response.get("status")
    if isinstance(status, str) and status:
        return status
    # LangChain AIMessage
    meta = response.get("response_metadata")
    if isinstance(meta, Mapping):
        for key in ("finish_reason", "stop_reason"):
            reason = meta.get(key)
            if isinstance(reason, str) and reason:
                return reason
    return None


def _extract_system_prompt(request: Any) -> str | None:
    if not isinstance(request, Mapping):
        return None
    messages = request.get("messages")
    if not isinstance(messages, list) and isinstance(kwargs := request.get("kwargs"), Mapping):
        messages = kwargs.get("messages")
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, Mapping) and msg.get("role") == "system":
                content = msg.get("content")
                if isinstance(content, str) and content:
                    return content
    if (
        isinstance(kwargs := request.get("kwargs"), Mapping)
        and isinstance(instructions := kwargs.get("instructions"), str)
        and instructions
    ):
        return instructions
    return None


def _build_findings(
    cassette: Cassette,
    step_insights: list[StepInsight],
    *,
    total_duration_ms: float,
    overhead_ms: float,
    payload_bytes: int,
    redactions_count: int,
    context_growth_factor: float | None,
    warn_cassette_kb: int,
) -> list[InsightFinding]:
    findings: list[InsightFinding] = []

    # 1. Duplicate calls (exact same step type, name, request_hash)
    for step_info in step_insights:
        if step_info.duplicate_of is not None:
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="duplicate_call",
                    title=f"Duplicate {step_info.type} call ({step_info.name})",
                    detail=(
                        f"Step #{step_info.index} repeats step #{step_info.duplicate_of} "
                        f"({step_info.type} {step_info.name!r}) with identical inputs — "
                        "possible retry loop or missing tool cache."
                    ),
                    step_index=step_info.index,
                )
            )

    # 2. Tool thrashing (same tool >= 3 consecutive times or >= 4 times total)
    tool_counts = Counter(s.name for s in step_insights if s.type == "tool")
    for tool_name, count in tool_counts.items():
        if count >= 4:
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="tool_thrashing",
                    title=f"High call volume on tool '{tool_name}' ({count}x)",
                    detail=(
                        f"Tool {tool_name!r} was called {count} times in a single case; "
                        "check for agent looping or overly granular tool calls."
                    ),
                )
            )

    # 3. Context bloat & attribution
    llm_steps = [s for s in step_insights if s.type == "llm" and s.input_tokens > 0]
    if len(llm_steps) >= 2:
        biggest_jump = max(
            (s for s in llm_steps[1:] if s.context_delta_tokens is not None),
            key=lambda s: s.context_delta_tokens or 0,
            default=None,
        )
        if context_growth_factor is not None and context_growth_factor >= 2.5:
            attribution = ""
            if biggest_jump is not None:
                prev_llm_idx = next(
                    (prev.index for prev in reversed(llm_steps) if prev.index < biggest_jump.index),
                    None,
                )
                if prev_llm_idx is not None:
                    between_tools = [
                        s
                        for s in step_insights
                        if prev_llm_idx < s.index < biggest_jump.index and s.type == "tool"
                    ]
                    if between_tools:
                        heaviest = max(between_tools, key=lambda s: s.response_bytes)
                        attribution = (
                            f" Largest driver: tool {heaviest.name!r} (#{heaviest.index}) "
                            f"returned {heaviest.response_bytes / 1024:.1f} KB before "
                            f"step #{biggest_jump.index} "
                            f"(+{biggest_jump.context_delta_tokens} input tokens)."
                        )
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="context_bloat",
                    title=f"Context grew {context_growth_factor:.1f}x across LLM turns",
                    detail=(
                        f"Input tokens grew from {llm_steps[0].input_tokens} to "
                        f"{max(s.input_tokens for s in llm_steps)} tokens."
                        f"{attribution}"
                    ),
                    step_index=biggest_jump.index if biggest_jump else None,
                )
            )

    # 4. Repeated identical system prompt across >= 3 LLM calls
    system_prompts = [
        prompt
        for step in cassette.steps
        if step.type == "llm" and (prompt := _extract_system_prompt(step.request)) is not None
    ]
    if len(system_prompts) >= 3:
        most_common_prompt, repeat_count = Counter(system_prompts).most_common(1)[0]
        if repeat_count >= 3:
            findings.append(
                InsightFinding(
                    severity="info",
                    code="repeated_system_prompt",
                    title=f"System prompt resent {repeat_count}x",
                    detail=(
                        f"An identical {len(most_common_prompt)}-char system prompt was sent "
                        f"{repeat_count} times; prompt caching can reduce repeated input cost."
                    ),
                )
            )

    # 5. Truncation / incomplete generation & step errors
    for step, step_info in zip(cassette.steps, step_insights, strict=True):
        if step.error:
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="step_error",
                    title=f"Recorded error in step #{step.index} ({step.name})",
                    detail=step.error,
                    step_index=step.index,
                )
            )
        if step_info.finish_reason in ("length", "max_tokens", "incomplete"):
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="truncated_output",
                    title=f"Truncated LLM response at step #{step.index}",
                    detail=(
                        f"Step #{step.index} ({step.name}) ended with "
                        f"finish_reason={step_info.finish_reason!r}; output may be cut off."
                    ),
                    step_index=step.index,
                )
            )

    # 6. Latency bottleneck / overhead
    if total_duration_ms >= 50.0 and step_insights:
        slowest = max(step_insights, key=lambda s: s.duration_ms)
        if slowest.duration_pct >= 60.0:
            findings.append(
                InsightFinding(
                    severity="info",
                    code="latency_bottleneck",
                    title=f"Latency dominated by #{slowest.index} {slowest.name}",
                    detail=(
                        f"Step #{slowest.index} ({slowest.type} {slowest.name!r}) took "
                        f"{slowest.duration_ms:.0f} ms "
                        f"({slowest.duration_pct:.0f}% of total runtime)."
                    ),
                    step_index=slowest.index,
                )
            )
        overhead_pct = (overhead_ms / total_duration_ms) * 100 if total_duration_ms > 0 else 0.0
        if overhead_ms >= 50.0 and overhead_pct >= 50.0:
            findings.append(
                InsightFinding(
                    severity="warning",
                    code="high_overhead",
                    title=f"Agent orchestration overhead is {overhead_pct:.0f}% of runtime",
                    detail=(
                        f"{overhead_ms:.0f} ms of {total_duration_ms:.0f} ms was spent outside "
                        "recorded LLM/tool calls (uninstrumented I/O, parsing, or sleeps)."
                    ),
                )
            )

    # 7. Payload size guard
    warn_bytes = warn_cassette_kb * 1024
    if payload_bytes >= warn_bytes:
        largest = max(step_insights, key=lambda s: s.total_bytes) if step_insights else None
        largest_note = (
            f" Largest step: #{largest.index} {largest.name!r} "
            f"({largest.total_bytes / 1024:.1f} KB)."
            if largest is not None
            else ""
        )
        findings.append(
            InsightFinding(
                severity="warning",
                code="oversized_cassette",
                title=(
                    f"Cassette size is {payload_bytes / 1024:.1f} KB "
                    f"(threshold {warn_cassette_kb} KB)"
                ),
                detail=f"Large cassettes slow down git diffs and CI checkout.{largest_note}",
                step_index=largest.index if largest else None,
            )
        )

    # 8. Missing final snapshot
    if cassette.steps and cassette.output is None:
        findings.append(
            InsightFinding(
                severity="info",
                code="missing_snapshot",
                title="No final snapshot recorded",
                detail="Call runlog.assert_snapshot(result) to lock the final agent output.",
            )
        )

    # 9. Redaction summary
    if redactions_count > 0:
        findings.append(
            InsightFinding(
                severity="info",
                code="redactions_applied",
                title=f"{redactions_count} secret value(s) redacted",
                detail="Sensitive fields or regex matches were replaced with [REDACTED].",
            )
        )

    return findings


def analyze_cassette(
    cassette: Cassette,
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> CaseInsights:
    """Compute deep telemetry and behavioral insights for one cassette."""

    total_step_duration = sum(step.duration_ms for step in cassette.steps)
    total_duration_ms = max(cassette.metrics.duration_ms, total_step_duration)
    overhead_ms = max(0.0, total_duration_ms - total_step_duration)

    seen_hashes: dict[tuple[str, str, str], int] = {}
    last_llm_input_tokens: int | None = None
    first_llm_input_tokens: int | None = None
    max_llm_input_tokens = 0

    step_insights: list[StepInsight] = []
    models_seen: list[str] = []
    tools_counter: Counter[str] = Counter()

    recorded_cost = 0.0
    estimated_cost = 0.0
    any_estimated = False
    llm_duration = 0.0
    tool_duration = 0.0
    total_in = 0
    total_out = 0
    redactions_count = _count_redactions(cassette.input) + _count_redactions(cassette.output)

    for step in cassette.steps:
        model = extract_model_name(step.request, step.response) if step.type == "llm" else None
        if model and model not in models_seen:
            models_seen.append(model)

        if step.type == "tool":
            tools_counter[step.name] += 1
            tool_duration += step.duration_ms
        else:
            llm_duration += step.duration_ms

        enriched = enrich_usage(
            step.usage,
            request=step.request,
            response=step.response,
            overrides=pricing_overrides,
        )
        is_estimated = step.usage.cost_usd == 0.0 and enriched.cost_usd > 0.0
        if is_estimated:
            any_estimated = True
        recorded_cost += step.usage.cost_usd
        estimated_cost += enriched.cost_usd

        total_in += step.usage.input_tokens
        total_out += step.usage.output_tokens

        key = (step.type, step.name, step.request_hash)
        duplicate_of = seen_hashes.get(key)
        if duplicate_of is None:
            seen_hashes[key] = step.index

        context_delta: int | None = None
        if step.type == "llm" and step.usage.input_tokens > 0:
            if first_llm_input_tokens is None:
                first_llm_input_tokens = step.usage.input_tokens
            if last_llm_input_tokens is not None:
                context_delta = step.usage.input_tokens - last_llm_input_tokens
            last_llm_input_tokens = step.usage.input_tokens
            max_llm_input_tokens = max(max_llm_input_tokens, step.usage.input_tokens)

        req_bytes = _json_bytes(step.request)
        resp_bytes = _json_bytes(step.response)
        step_redactions = _count_redactions(step.request) + _count_redactions(step.response)
        redactions_count += step_redactions

        duration_pct = (
            (step.duration_ms / total_duration_ms) * 100.0 if total_duration_ms > 0 else 0.0
        )

        step_insights.append(
            StepInsight(
                index=step.index,
                type=step.type,
                name=step.name,
                model=model,
                finish_reason=_extract_finish_reason(step.response) if step.type == "llm" else None,
                input_tokens=step.usage.input_tokens,
                output_tokens=step.usage.output_tokens,
                cost_usd=round(enriched.cost_usd, 8),
                cost_estimated=is_estimated,
                duration_ms=step.duration_ms,
                duration_pct=round(duration_pct, 1),
                request_bytes=req_bytes,
                response_bytes=resp_bytes,
                total_bytes=req_bytes + resp_bytes,
                redactions=step_redactions,
                duplicate_of=duplicate_of,
                context_delta_tokens=context_delta,
            )
        )

    payload_bytes = len(cassette.to_json().encode("utf-8"))
    growth_factor: float | None = None
    if (
        first_llm_input_tokens is not None
        and first_llm_input_tokens > 0
        and sum(1 for s in step_insights if s.type == "llm" and s.input_tokens > 0) >= 2
    ):
        growth_factor = round(max_llm_input_tokens / first_llm_input_tokens, 2)

    findings = _build_findings(
        cassette,
        step_insights,
        total_duration_ms=total_duration_ms,
        overhead_ms=overhead_ms,
        payload_bytes=payload_bytes,
        redactions_count=redactions_count,
        context_growth_factor=growth_factor,
        warn_cassette_kb=warn_cassette_kb,
    )

    return CaseInsights(
        case=cassette.case,
        steps_total=len(cassette.steps),
        llm_steps=sum(1 for step in cassette.steps if step.type == "llm"),
        tool_steps=sum(1 for step in cassette.steps if step.type == "tool"),
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        total_tokens=total_in + total_out,
        recorded_cost_usd=round(recorded_cost, 8),
        estimated_cost_usd=round(estimated_cost, 8),
        cost_is_estimated=any_estimated,
        total_duration_ms=total_duration_ms,
        llm_duration_ms=llm_duration,
        tool_duration_ms=tool_duration,
        overhead_duration_ms=overhead_ms,
        payload_bytes=payload_bytes,
        redactions_count=redactions_count,
        models_used=tuple(models_seen),
        tools_used=dict(tools_counter),
        context_growth_factor=growth_factor,
        steps=tuple(step_insights),
        findings=tuple(findings),
    )


def analyze_suite(
    cassettes: Sequence[Cassette],
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> SuiteInsights:
    """Aggregate behavioral, cost, latency, and tool insights across cassettes."""

    case_insights = [
        analyze_cassette(
            cassette,
            warn_cassette_kb=warn_cassette_kb,
            pricing_overrides=pricing_overrides,
        )
        for cassette in cassettes
    ]

    tool_calls: Counter[str] = Counter()
    tool_durations: dict[str, float] = {}
    tool_bytes: dict[str, int] = {}
    models_seen: list[str] = []

    for ci in case_insights:
        for model in ci.models_used:
            if model not in models_seen:
                models_seen.append(model)
        for step in ci.steps:
            if step.type == "tool":
                tool_calls[step.name] += 1
                tool_durations[step.name] = tool_durations.get(step.name, 0.0) + step.duration_ms
                tool_bytes[step.name] = tool_bytes.get(step.name, 0) + step.response_bytes

    tools = tuple(
        ToolStats(
            name=name,
            calls=calls,
            total_duration_ms=tool_durations[name],
            avg_duration_ms=tool_durations[name] / calls,
            total_response_bytes=tool_bytes[name],
        )
        for name, calls in tool_calls.most_common()
    )

    return SuiteInsights(
        cases_count=len(case_insights),
        total_steps=sum(c.steps_total for c in case_insights),
        total_llm_steps=sum(c.llm_steps for c in case_insights),
        total_tool_steps=sum(c.tool_steps for c in case_insights),
        total_input_tokens=sum(c.total_input_tokens for c in case_insights),
        total_output_tokens=sum(c.total_output_tokens for c in case_insights),
        total_tokens=sum(c.total_tokens for c in case_insights),
        total_cost_usd=round(sum(c.effective_cost_usd for c in case_insights), 8),
        total_duration_ms=sum(c.total_duration_ms for c in case_insights),
        total_payload_bytes=sum(c.payload_bytes for c in case_insights),
        total_warnings=sum(c.warning_count for c in case_insights),
        cases=tuple(case_insights),
        tools=tools,
        models_used=tuple(models_seen),
    )
