"""File-system watcher that re-analyzes cassettes on change and prints a compact diff."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from runlog.cassette import Cassette
from runlog.errors import RunlogError
from runlog.insights import CaseInsights, analyze_cassette
from runlog.pricing import ModelPricing


def _load_safe(path: Path) -> Cassette | None:
    try:
        return Cassette.from_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _warning_codes(insights: CaseInsights) -> set[str]:
    return {f.code for f in insights.findings if f.severity == "warning"}


def _format_event_line(insights: CaseInsights, *, prev: CaseInsights | None) -> str:
    ts = datetime.now(UTC).strftime("%H:%M:%S")
    ms = f"{insights.total_duration_ms:.0f}ms"
    tok = f"{insights.total_tokens} tok"
    cost = f"${insights.effective_cost_usd:.4f}"
    steps = f"{insights.steps_total} steps"

    new_warnings = _warning_codes(insights)
    old_warnings = _warning_codes(prev) if prev is not None else set()

    resolved = old_warnings - new_warnings
    appeared = new_warnings - old_warnings

    if not new_warnings:
        suffix = "✓ resolved: " + ", ".join(sorted(resolved)) if resolved else "✓ no warnings"
    elif appeared:
        first = next(f for f in insights.findings if f.severity == "warning" and f.code in appeared)
        suffix = f"WARN new: {first.title}"
    else:
        first = next(f for f in insights.findings if f.severity == "warning")
        suffix = f"WARN {first.code}: {first.title}"

    return f"[{ts}] {insights.case}  {steps}  {tok}  {cost}  {ms}  {suffix}"


def watch(
    cassette_dir: Path,
    *,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
    warn_cassette_kb: int = 256,
) -> None:
    """Watch cassette_dir for .json changes and print a compact insight diff on each event."""

    try:
        import watchfiles
    except ModuleNotFoundError as exc:
        raise RunlogError("watchfiles package required: pip install runlog-dev[watch]") from exc

    cassette_dir = Path(cassette_dir)
    previous: dict[str, CaseInsights] = {}

    print(f"watching {cassette_dir}  (Ctrl+C to stop)")

    kwargs: dict[str, Any] = {}

    try:
        for changes in watchfiles.watch(cassette_dir, **kwargs):
            for _change_type, raw_path in changes:
                path = Path(raw_path)
                if path.suffix != ".json":
                    continue
                cassette = _load_safe(path)
                if cassette is None:
                    continue
                insights = analyze_cassette(
                    cassette,
                    warn_cassette_kb=warn_cassette_kb,
                    pricing_overrides=pricing_overrides,
                )
                prev = previous.get(cassette.case)
                print(_format_event_line(insights, prev=prev))
                previous[cassette.case] = insights
    except KeyboardInterrupt:
        print("stopped.")
