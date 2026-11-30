"""Command-line interface for inspecting, analyzing, and diffing cassettes."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from runlog import __version__
from runlog.cassette import Cassette
from runlog.config import Config, load_config
from runlog.diff import diff_cassettes, format_diff_markdown, format_diff_text
from runlog.errors import CassetteError, RunlogError
from runlog.insights import CaseInsights, SuiteInsights, analyze_cassette, analyze_suite
from runlog.report import render_html, render_suite_html
from runlog.storage import CassetteStore


def _load_cli_config(args: argparse.Namespace) -> Config:
    return load_config(Path.cwd(), cassette_dir=args.directory)


def _store(config: Config) -> CassetteStore:
    return CassetteStore(config.cassette_dir)


def _load_all_cassettes(store: CassetteStore) -> list[Cassette]:
    return [store.load(summary.case) for summary in store.list()]


def _load_case_or_path(target: str, store: CassetteStore) -> Cassette:
    candidate = Path(target)
    if candidate.is_file():
        try:
            return Cassette.from_json(candidate.read_text(encoding="utf-8"))
        except OSError as exc:
            raise CassetteError(f"could not read cassette {candidate}: {exc}") from exc
    return store.load(target)


def _format_size(num_bytes: int) -> str:
    return f"{num_bytes / 1024:.1f}KB" if num_bytes >= 1024 else f"{num_bytes}B"


def _print_case_insights(insights: CaseInsights) -> None:
    if not insights.findings:
        print("\ninsights: no warnings or anomalies detected")
        return
    print("\ninsights:")
    for finding in insights.findings:
        step_note = f" [step #{finding.step_index}]" if finding.step_index is not None else ""
        print(f"  [{finding.severity.upper():7}] {finding.title}{step_note}")
        print(f"            {finding.detail}")


def _print_suite_insights(suite: SuiteInsights) -> None:
    print(
        f"cases: {suite.cases_count}  steps: {suite.total_steps} "
        f"({suite.total_llm_steps} llm / {suite.total_tool_steps} tool)  "
        f"tokens: {suite.total_input_tokens}->{suite.total_output_tokens}  "
        f"cost: ${suite.total_cost_usd:.4f}  "
        f"duration: {suite.total_duration_ms:.0f} ms  "
        f"size: {_format_size(suite.total_payload_bytes)}"
    )
    if suite.models_used:
        print(f"models: {', '.join(suite.models_used)}")
    if suite.tools:
        print("\ntools:")
        for tool in suite.tools:
            print(
                f"  {tool.name:28} {tool.calls:3} calls  "
                f"{tool.total_duration_ms:7.1f} ms total ({tool.avg_duration_ms:5.1f} ms avg)  "
                f"{_format_size(tool.total_response_bytes)} output"
            )
    warnings = [
        (case.case, finding)
        for case in suite.cases
        for finding in case.findings
        if finding.severity == "warning"
    ]
    if warnings:
        print(f"\nwarnings ({len(warnings)}):")
        for case_name, finding in warnings:
            print(f"  [{case_name}] {finding.title}: {finding.detail}")
    else:
        print("\nwarnings: none")


def _cmd_list(args: argparse.Namespace) -> int:
    config = _load_cli_config(args)
    store = _store(config)
    summaries = store.list()
    if not summaries:
        if args.json:
            print("[]")
        else:
            print(f"no cassettes in {store.root}")
        return 0

    cassettes = [store.load(summary.case) for summary in summaries]
    suite = analyze_suite(
        cassettes,
        warn_cassette_kb=config.warn_cassette_kb,
        pricing_overrides=config.pricing_map(),
    )
    if args.json:
        print(json.dumps(suite.to_dict(), indent=2, ensure_ascii=False))
        return 0

    for summary, insights in zip(summaries, suite.cases, strict=True):
        warn_note = f"  !{insights.warning_count}w" if insights.warning_count else ""
        est_note = "~" if insights.cost_is_estimated else " "
        print(
            f"{summary.case:32} {summary.steps:3} steps "
            f"({insights.llm_steps}L/{insights.tool_steps}T)  "
            f"{insights.total_tokens:6} tok  {est_note}${insights.effective_cost_usd:.4f}  "
            f"{insights.total_duration_ms:6.0f} ms  {_format_size(insights.payload_bytes):>7}  "
            f"{summary.created_at:%Y-%m-%d %H:%M}{warn_note}"
        )
    print(
        f"\ntotal: {suite.cases_count} cases, {suite.total_steps} steps, "
        f"{suite.total_tokens} tok, ${suite.total_cost_usd:.4f}, "
        f"{suite.total_duration_ms:.0f} ms, {suite.total_warnings} warnings"
    )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    config = _load_cli_config(args)
    cassette = _store(config).load(args.case)
    if args.json:
        print(cassette.to_json())
        return 0

    insights = analyze_cassette(
        cassette,
        warn_cassette_kb=config.warn_cassette_kb,
        pricing_overrides=config.pricing_map(),
    )
    print(f"case: {cassette.case}")
    print(f"created: {cassette.created_at.isoformat()}")
    if cassette.git_sha:
        print(f"git_sha: {cassette.git_sha}")
    if insights.models_used:
        print(f"models: {', '.join(insights.models_used)}")
    cost_prefix = "~" if insights.cost_is_estimated else ""
    print(
        f"steps: {len(cassette.steps)} ({insights.llm_steps} llm / {insights.tool_steps} tool)  "
        f"duration: {insights.total_duration_ms:.0f} ms "
        f"(llm {insights.llm_duration_ms:.0f} / tool {insights.tool_duration_ms:.0f} / "
        f"overhead {insights.overhead_duration_ms:.0f})  "
        f"cost: {cost_prefix}${insights.effective_cost_usd:.4f}  "
        f"size: {_format_size(insights.payload_bytes)}"
    )
    if insights.context_growth_factor is not None:
        print(f"context_growth: {insights.context_growth_factor:.1f}x")
    print()

    for step, info in zip(cassette.steps, insights.steps, strict=True):
        usage = ""
        if info.input_tokens or info.output_tokens:
            delta = (
                f" ({info.context_delta_tokens:+d})"
                if info.context_delta_tokens is not None and info.context_delta_tokens != 0
                else ""
            )
            usage = f"  {info.input_tokens}->{info.output_tokens} tok{delta}"
        cost = f"  ${info.cost_usd:.4f}" if info.cost_usd else ""
        tags: list[str] = []
        if info.model:
            tags.append(info.model)
        if info.duplicate_of is not None:
            tags.append(f"dup:#{info.duplicate_of}")
        if info.finish_reason and info.finish_reason != "stop":
            tags.append(info.finish_reason)
        tag_str = f"  [{', '.join(tags)}]" if tags else ""
        print(
            f"#{step.index} {step.type:4} {step.name}{usage}{cost}  "
            f"{step.duration_ms:.0f} ms ({info.duration_pct:.0f}%)  "
            f"{_format_size(info.total_bytes)}{tag_str}"
        )
        if step.error:
            print(f"    error: {step.error}")

    _print_case_insights(insights)

    if cassette.output is not None:
        print("\noutput:")
        print(json.dumps(cassette.output, indent=2, ensure_ascii=False, default=str))
    return 0


def _cmd_insights(args: argparse.Namespace) -> int:
    config = _load_cli_config(args)
    store = _store(config)
    if args.case is not None:
        cassette = store.load(args.case)
        insights = analyze_cassette(
            cassette,
            warn_cassette_kb=config.warn_cassette_kb,
            pricing_overrides=config.pricing_map(),
        )
        if args.json:
            print(json.dumps(insights.to_dict(), indent=2, ensure_ascii=False))
            return 0
        print(
            f"case: {insights.case}  steps: {insights.steps_total}  "
            f"tokens: {insights.total_input_tokens}->{insights.total_output_tokens}  "
            f"cost: ${insights.effective_cost_usd:.4f}  "
            f"duration: {insights.total_duration_ms:.0f} ms  "
            f"size: {_format_size(insights.payload_bytes)}"
        )
        _print_case_insights(insights)
        return 0

    cassettes = _load_all_cassettes(store)
    if not cassettes:
        if args.json:
            print(json.dumps({"cases_count": 0, "cases": []}, indent=2))
        else:
            print(f"no cassettes in {store.root}")
        return 0
    suite = analyze_suite(
        cassettes,
        warn_cassette_kb=config.warn_cassette_kb,
        pricing_overrides=config.pricing_map(),
    )
    if args.json:
        print(json.dumps(suite.to_dict(), indent=2, ensure_ascii=False))
        return 0
    _print_suite_insights(suite)
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    config = _load_cli_config(args)
    store = _store(config)
    left = _load_case_or_path(args.left, store)
    right = _load_case_or_path(args.right, store)
    diff = diff_cassettes(
        left,
        right,
        left_label=args.left,
        right_label=args.right,
        pricing_overrides=config.pricing_map(),
    )
    if args.format == "json":
        print(json.dumps(diff.to_dict(), indent=2, ensure_ascii=False))
    elif args.format == "markdown":
        print(format_diff_markdown(diff))
    else:
        print(format_diff_text(diff))
    if args.exit_code and diff.has_changes:
        return 1
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    config = _load_cli_config(args)
    store = _store(config)
    if args.all:
        cassettes = _load_all_cassettes(store)
        destination = Path(args.out) if args.out else Path("runlog-suite-report.html")
        destination.write_text(
            render_suite_html(
                cassettes,
                warn_cassette_kb=config.warn_cassette_kb,
                pricing_overrides=config.pricing_map(),
            ),
            encoding="utf-8",
        )
        print(f"wrote {destination}")
        return 0

    if not args.case:
        raise RunlogError("specify a CASE name or pass --all")
    cassette = store.load(args.case)
    destination = Path(args.out) if args.out else Path(f"{cassette.case}-report.html")
    destination.write_text(
        render_html(
            cassette,
            warn_cassette_kb=config.warn_cassette_kb,
            pricing_overrides=config.pricing_map(),
        ),
        encoding="utf-8",
    )
    print(f"wrote {destination}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the ``runlog`` argument parser."""

    parser = argparse.ArgumentParser(
        prog="runlog",
        description="Record, replay, analyze, diff, and regression-test AI agent runs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List recorded cassettes.")
    list_parser.add_argument(
        "--dir", dest="directory", type=Path, default=None, help="Cassette directory."
    )
    list_parser.add_argument("--json", action="store_true", help="Print suite summary JSON.")
    list_parser.set_defaults(func=_cmd_list)

    show_parser = subparsers.add_parser("show", help="Show a cassette timeline and insights.")
    show_parser.add_argument("case")
    show_parser.add_argument("--dir", dest="directory", type=Path, default=None)
    show_parser.add_argument("--json", action="store_true", help="Print raw JSON.")
    show_parser.set_defaults(func=_cmd_show)

    insights_parser = subparsers.add_parser(
        "insights", help="Show behavioral, cost, latency, and payload insights."
    )
    insights_parser.add_argument("case", nargs="?", default=None)
    insights_parser.add_argument("--dir", dest="directory", type=Path, default=None)
    insights_parser.add_argument("--json", action="store_true", help="Print insights JSON.")
    insights_parser.set_defaults(func=_cmd_insights)

    diff_parser = subparsers.add_parser("diff", help="Diff two cassettes (by case name or path).")
    diff_parser.add_argument("left")
    diff_parser.add_argument("right")
    diff_parser.add_argument("--dir", dest="directory", type=Path, default=None)
    diff_parser.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Output format.",
    )
    diff_parser.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit with code 1 when differences are detected.",
    )
    diff_parser.set_defaults(func=_cmd_diff)

    report_parser = subparsers.add_parser("report", help="Render a self-contained HTML report.")
    report_parser.add_argument("case", nargs="?", default=None)
    report_parser.add_argument("--all", action="store_true", help="Render a suite overview report.")
    report_parser.add_argument("--dir", dest="directory", type=Path, default=None)
    report_parser.add_argument("--out", type=Path, default=None)
    report_parser.set_defaults(func=_cmd_report)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""

    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Any = getattr(args, "func", None)
    if handler is None:
        parser.error("missing command")
    try:
        return int(handler(args))
    except RunlogError as exc:
        print(f"runlog: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
