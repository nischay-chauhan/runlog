"""Command-line interface for inspecting recorded cassettes."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from runlog import __version__
from runlog.config import load_config
from runlog.errors import RunlogError
from runlog.report import render_html
from runlog.storage import CassetteStore


def _store(args: argparse.Namespace) -> CassetteStore:
    config = load_config(Path.cwd(), cassette_dir=args.directory)
    return CassetteStore(config.cassette_dir)


def _cmd_list(args: argparse.Namespace) -> int:
    store = _store(args)
    summaries = store.list()
    if not summaries:
        print(f"no cassettes in {store.root}")
        return 0
    for summary in summaries:
        print(
            f"{summary.case:40} {summary.steps:3} steps  "
            f"${summary.cost_usd:.4f}  {summary.created_at:%Y-%m-%d %H:%M}"
        )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    cassette = _store(args).load(args.case)
    if args.json:
        print(cassette.to_json())
        return 0

    print(f"case: {cassette.case}")
    print(f"created: {cassette.created_at.isoformat()}")
    print(
        f"steps: {len(cassette.steps)}  "
        f"duration: {cassette.metrics.duration_ms:.0f} ms  "
        f"cost: ${cassette.metrics.cost_usd:.4f}"
    )
    print()
    for step in cassette.steps:
        usage = ""
        if step.usage.input_tokens or step.usage.output_tokens:
            usage = f"  {step.usage.input_tokens}->{step.usage.output_tokens} tok"
        print(f"#{step.index} {step.type:4} {step.name}{usage}  {step.duration_ms:.0f} ms")
        if step.error:
            print(f"    error: {step.error}")
    if cassette.output is not None:
        print("\noutput:")
        print(json.dumps(cassette.output, indent=2, ensure_ascii=False, default=str))
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    cassette = _store(args).load(args.case)
    destination = Path(args.out) if args.out else Path(f"{cassette.case}-report.html")
    destination.write_text(render_html(cassette), encoding="utf-8")
    print(f"wrote {destination}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the ``runlog`` argument parser."""

    parser = argparse.ArgumentParser(
        prog="runlog",
        description="Record, replay, and regression-test AI agent runs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List recorded cassettes.")
    list_parser.add_argument(
        "--dir", dest="directory", type=Path, default=None, help="Cassette directory."
    )
    list_parser.set_defaults(func=_cmd_list)

    show_parser = subparsers.add_parser("show", help="Show a cassette timeline.")
    show_parser.add_argument("case")
    show_parser.add_argument("--dir", dest="directory", type=Path, default=None)
    show_parser.add_argument("--json", action="store_true", help="Print raw JSON.")
    show_parser.set_defaults(func=_cmd_show)

    report_parser = subparsers.add_parser("report", help="Render a self-contained HTML report.")
    report_parser.add_argument("case")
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
