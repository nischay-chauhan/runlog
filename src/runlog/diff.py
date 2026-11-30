"""Structural diffing between two Runlog cassettes."""

from __future__ import annotations

import difflib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from runlog.cassette import Cassette, Step, jsonable
from runlog.insights import CaseInsights, analyze_cassette
from runlog.pricing import ModelPricing

StepDiffStatus = Literal[
    "unchanged",
    "request_changed",
    "response_changed",
    "both_changed",
    "added",
    "removed",
]


@dataclass(frozen=True, slots=True)
class StepDiff:
    """Comparison of a single aligned, added, or removed step."""

    status: StepDiffStatus
    type: Literal["llm", "tool"]
    name: str
    left_index: int | None
    right_index: int | None
    input_tokens_delta: int
    output_tokens_delta: int
    cost_usd_delta: float
    duration_ms_delta: float
    request_diff: str = ""
    response_diff: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CassetteDiff:
    """Full structural and metric diff between two cassettes."""

    left_label: str
    right_label: str
    left_insights: CaseInsights
    right_insights: CaseInsights
    steps: tuple[StepDiff, ...]
    output_changed: bool
    output_diff: str
    steps_delta: int
    llm_steps_delta: int
    tool_steps_delta: int
    input_tokens_delta: int
    output_tokens_delta: int
    cost_usd_delta: float
    duration_ms_delta: float
    payload_bytes_delta: int
    summary: tuple[str, ...]

    @property
    def has_changes(self) -> bool:
        return self.output_changed or any(step.status != "unchanged" for step in self.steps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "left_label": self.left_label,
            "right_label": self.right_label,
            "has_changes": self.has_changes,
            "output_changed": self.output_changed,
            "output_diff": self.output_diff,
            "deltas": {
                "steps": self.steps_delta,
                "llm_steps": self.llm_steps_delta,
                "tool_steps": self.tool_steps_delta,
                "input_tokens": self.input_tokens_delta,
                "output_tokens": self.output_tokens_delta,
                "cost_usd": self.cost_usd_delta,
                "duration_ms": self.duration_ms_delta,
                "payload_bytes": self.payload_bytes_delta,
            },
            "summary": list(self.summary),
            "steps": [step.to_dict() for step in self.steps],
        }


def _unified_json_diff(
    left_value: Any,
    right_value: Any,
    *,
    fromfile: str,
    tofile: str,
    max_lines: int = 40,
) -> str:
    left_text = json.dumps(jsonable(left_value), indent=2, sort_keys=True, ensure_ascii=False)
    right_text = json.dumps(jsonable(right_value), indent=2, sort_keys=True, ensure_ascii=False)
    if left_text == right_text:
        return ""
    lines = list(
        difflib.unified_diff(
            left_text.splitlines(),
            right_text.splitlines(),
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
        )
    )
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines
        lines = [*lines[:max_lines], f"... ({omitted} more diff lines omitted)"]
    return "\n".join(lines)


def _compare_pair(
    left: Step,
    right: Step,
    left_cost: float,
    right_cost: float,
    *,
    left_label: str,
    right_label: str,
) -> StepDiff:
    req_changed = left.request_hash != right.request_hash or jsonable(left.request) != jsonable(
        right.request
    )
    resp_changed = jsonable(left.response) != jsonable(right.response)

    status: StepDiffStatus
    if req_changed and resp_changed:
        status = "both_changed"
    elif req_changed:
        status = "request_changed"
    elif resp_changed:
        status = "response_changed"
    else:
        status = "unchanged"

    request_diff = (
        _unified_json_diff(
            left.request,
            right.request,
            fromfile=f"{left_label}#{left.index}.request",
            tofile=f"{right_label}#{right.index}.request",
        )
        if req_changed
        else ""
    )
    response_diff = (
        _unified_json_diff(
            left.response,
            right.response,
            fromfile=f"{left_label}#{left.index}.response",
            tofile=f"{right_label}#{right.index}.response",
        )
        if resp_changed
        else ""
    )

    return StepDiff(
        status=status,
        type=right.type,
        name=right.name,
        left_index=left.index,
        right_index=right.index,
        input_tokens_delta=right.usage.input_tokens - left.usage.input_tokens,
        output_tokens_delta=right.usage.output_tokens - left.usage.output_tokens,
        cost_usd_delta=round(right_cost - left_cost, 8),
        duration_ms_delta=right.duration_ms - left.duration_ms,
        request_diff=request_diff,
        response_diff=response_diff,
    )


def diff_cassettes(
    left: Cassette,
    right: Cassette,
    *,
    left_label: str | None = None,
    right_label: str | None = None,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> CassetteDiff:
    """Compare two cassettes by step alignment, payloads, cost, latency, and output."""

    l_label = left_label or left.case
    r_label = right_label or right.case

    l_insights = analyze_cassette(left, pricing_overrides=pricing_overrides)
    r_insights = analyze_cassette(right, pricing_overrides=pricing_overrides)

    left_keys = [(step.type, step.name) for step in left.steps]
    right_keys = [(step.type, step.name) for step in right.steps]
    matcher = difflib.SequenceMatcher(a=left_keys, b=right_keys, autojunk=False)

    step_diffs: list[StepDiff] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for l_idx, r_idx in zip(range(i1, i2), range(j1, j2), strict=True):
                step_diffs.append(
                    _compare_pair(
                        left.steps[l_idx],
                        right.steps[r_idx],
                        l_insights.steps[l_idx].cost_usd,
                        r_insights.steps[r_idx].cost_usd,
                        left_label=l_label,
                        right_label=r_label,
                    )
                )
        elif tag in ("replace", "delete", "insert"):
            for l_idx in range(i1, i2):
                step = left.steps[l_idx]
                cost = l_insights.steps[l_idx].cost_usd
                step_diffs.append(
                    StepDiff(
                        status="removed",
                        type=step.type,
                        name=step.name,
                        left_index=step.index,
                        right_index=None,
                        input_tokens_delta=-step.usage.input_tokens,
                        output_tokens_delta=-step.usage.output_tokens,
                        cost_usd_delta=round(-cost, 8),
                        duration_ms_delta=-step.duration_ms,
                    )
                )
            for r_idx in range(j1, j2):
                step = right.steps[r_idx]
                cost = r_insights.steps[r_idx].cost_usd
                step_diffs.append(
                    StepDiff(
                        status="added",
                        type=step.type,
                        name=step.name,
                        left_index=None,
                        right_index=step.index,
                        input_tokens_delta=step.usage.input_tokens,
                        output_tokens_delta=step.usage.output_tokens,
                        cost_usd_delta=round(cost, 8),
                        duration_ms_delta=step.duration_ms,
                    )
                )

    output_diff = _unified_json_diff(
        left.output,
        right.output,
        fromfile=f"{l_label}.output",
        tofile=f"{r_label}.output",
    )
    output_changed = bool(output_diff)

    steps_delta = r_insights.steps_total - l_insights.steps_total
    llm_delta = r_insights.llm_steps - l_insights.llm_steps
    tool_delta = r_insights.tool_steps - l_insights.tool_steps
    in_delta = r_insights.total_input_tokens - l_insights.total_input_tokens
    out_delta = r_insights.total_output_tokens - l_insights.total_output_tokens
    cost_delta = round(r_insights.effective_cost_usd - l_insights.effective_cost_usd, 8)
    duration_delta = r_insights.total_duration_ms - l_insights.total_duration_ms
    bytes_delta = r_insights.payload_bytes - l_insights.payload_bytes

    summary: list[str] = []
    for sd in step_diffs:
        if sd.status == "added":
            summary.append(f"Added {sd.type} step #{sd.right_index}: {sd.name}")
        elif sd.status == "removed":
            summary.append(f"Removed {sd.type} step #{sd.left_index}: {sd.name}")
        elif sd.status != "unchanged":
            summary.append(
                f"Changed {sd.type} step {sd.name!r} (#{sd.left_index} -> #{sd.right_index}): "
                f"{sd.status.replace('_', ' ')}"
            )
    if in_delta or out_delta:
        summary.append(f"Token delta: {in_delta:+d} input, {out_delta:+d} output")
    if cost_delta:
        summary.append(f"Cost delta: ${cost_delta:+.4f}")
    if output_changed:
        summary.append("Final output changed")
    if not summary:
        summary.append("No behavioral or output differences detected")

    return CassetteDiff(
        left_label=l_label,
        right_label=r_label,
        left_insights=l_insights,
        right_insights=r_insights,
        steps=tuple(step_diffs),
        output_changed=output_changed,
        output_diff=output_diff,
        steps_delta=steps_delta,
        llm_steps_delta=llm_delta,
        tool_steps_delta=tool_delta,
        input_tokens_delta=in_delta,
        output_tokens_delta=out_delta,
        cost_usd_delta=cost_delta,
        duration_ms_delta=duration_delta,
        payload_bytes_delta=bytes_delta,
        summary=tuple(summary),
    )


def format_diff_text(diff: CassetteDiff) -> str:
    """Format a cassette diff for terminal output."""

    lines = [
        f"diff: {diff.left_label} -> {diff.right_label}",
        (
            f"steps: {diff.left_insights.steps_total} -> {diff.right_insights.steps_total} "
            f"({diff.steps_delta:+d})  "
            f"tokens: {diff.left_insights.total_tokens} -> {diff.right_insights.total_tokens} "
            f"({diff.input_tokens_delta + diff.output_tokens_delta:+d})  "
            f"cost: ${diff.left_insights.effective_cost_usd:.4f} -> "
            f"${diff.right_insights.effective_cost_usd:.4f} ({diff.cost_usd_delta:+.4f})  "
            f"duration: {diff.duration_ms_delta:+.0f} ms"
        ),
        "",
        "summary:",
        *(f"  - {item}" for item in diff.summary),
        "",
        "steps:",
    ]

    for step in diff.steps:
        pos = (
            f"#{step.right_index}"
            if step.left_index is None
            else (
                f"#{step.left_index}"
                if step.right_index is None or step.left_index == step.right_index
                else f"#{step.left_index}->{step.right_index}"
            )
        )
        tok = (
            f"  tok({step.input_tokens_delta:+d}/{step.output_tokens_delta:+d})"
            if step.input_tokens_delta or step.output_tokens_delta
            else ""
        )
        lines.append(f"  [{step.status:16}] {pos:7} {step.type:4} {step.name}{tok}")
        if step.request_diff:
            lines.extend(f"    {row}" for row in step.request_diff.splitlines())
        if step.response_diff:
            lines.extend(f"    {row}" for row in step.response_diff.splitlines())

    if diff.output_diff:
        lines.extend(["", "output diff:", diff.output_diff])

    return "\n".join(lines)


def format_diff_markdown(diff: CassetteDiff) -> str:
    """Format a cassette diff as GitHub-flavored Markdown for PR summaries."""

    lines = [
        f"### Runlog diff: `{diff.left_label}` -> `{diff.right_label}`",
        "",
        "| Metric | Baseline | Current | Delta |",
        "|---|---:|---:|---:|",
        (
            f"| Steps | {diff.left_insights.steps_total} | {diff.right_insights.steps_total} | "
            f"{diff.steps_delta:+d} |"
        ),
        (
            f"| Input tokens | {diff.left_insights.total_input_tokens} | "
            f"{diff.right_insights.total_input_tokens} | {diff.input_tokens_delta:+d} |"
        ),
        (
            f"| Output tokens | {diff.left_insights.total_output_tokens} | "
            f"{diff.right_insights.total_output_tokens} | {diff.output_tokens_delta:+d} |"
        ),
        (
            f"| Cost (USD) | ${diff.left_insights.effective_cost_usd:.4f} | "
            f"${diff.right_insights.effective_cost_usd:.4f} | ${diff.cost_usd_delta:+.4f} |"
        ),
        (
            f"| Duration | {diff.left_insights.total_duration_ms:.0f} ms | "
            f"{diff.right_insights.total_duration_ms:.0f} ms | {diff.duration_ms_delta:+.0f} ms |"
        ),
        "",
        "**Behavioral summary**",
        *(f"- {item}" for item in diff.summary),
    ]

    changed_steps = [s for s in diff.steps if s.status != "unchanged"]
    if changed_steps:
        lines.extend(["", "**Step changes**"])
        for step in changed_steps:
            lines.append(f"- `{step.status}` `{step.type}:{step.name}`")
            if step.request_diff:
                lines.extend(["```diff", step.request_diff, "```"])
            if step.response_diff:
                lines.extend(["```diff", step.response_diff, "```"])

    if diff.output_diff:
        lines.extend(["", "**Final output diff**", "```diff", diff.output_diff, "```"])

    return "\n".join(lines)
