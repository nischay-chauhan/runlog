"""Pull-request cassette comparison and Markdown summary generation."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from runlog.cassette import Cassette
from runlog.diff import CassetteDiff, diff_cassettes, format_diff_markdown
from runlog.errors import CassetteError
from runlog.insights import SuiteInsights, analyze_suite
from runlog.pricing import ModelPricing


@dataclass(frozen=True, slots=True)
class PRSummary:
    """Comparison of cassette suites between a base revision and the current head."""

    base_label: str
    head_label: str
    base_suite: SuiteInsights
    head_suite: SuiteInsights
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[CassetteDiff, ...]
    unchanged: tuple[str, ...]

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    @property
    def has_warnings(self) -> bool:
        return self.head_suite.total_warnings > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_label": self.base_label,
            "head_label": self.head_label,
            "has_changes": self.has_changes,
            "has_warnings": self.has_warnings,
            "added": list(self.added),
            "removed": list(self.removed),
            "unchanged": list(self.unchanged),
            "changed": [item.to_dict() for item in self.changed],
            "base_suite": self.base_suite.to_dict(),
            "head_suite": self.head_suite.to_dict(),
        }


def load_cassettes_from_dir(directory: Path) -> dict[str, Cassette]:
    """Load all valid cassette JSON files from ``directory`` keyed by case name."""

    if not directory.is_dir():
        return {}
    loaded: dict[str, Cassette] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            cassette = Cassette.from_json(path.read_text(encoding="utf-8"))
        except (OSError, CassetteError):
            continue
        loaded[cassette.case] = cassette
    return loaded


def load_cassettes_from_git_ref(
    ref: str,
    cassette_dir: Path,
    *,
    repo_root: Path | None = None,
) -> dict[str, Cassette]:
    """Load cassettes as they existed at git revision ``ref``."""

    root = (repo_root or Path.cwd()).resolve()
    resolved_dir = cassette_dir.resolve()
    try:
        rel_dir = resolved_dir.relative_to(root)
    except ValueError:
        rel_dir = cassette_dir

    rel_posix = rel_dir.as_posix()
    ls_proc = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", ref, "--", rel_posix],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if ls_proc.returncode != 0:
        return {}

    loaded: dict[str, Cassette] = {}
    prefix = f"{rel_posix.rstrip('/')}/" if rel_posix not in ("", ".") else ""
    for line in ls_proc.stdout.splitlines():
        entry = line.strip()
        if not entry.endswith(".json"):
            continue
        if prefix and "/" in entry[len(prefix) :]:
            continue
        show_proc = subprocess.run(
            ["git", "show", f"{ref}:{entry}"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if show_proc.returncode != 0:
            continue
        try:
            cassette = Cassette.from_json(show_proc.stdout)
        except CassetteError:
            continue
        loaded[cassette.case] = cassette
    return loaded


def build_pr_summary(
    base_cassettes: Mapping[str, Cassette],
    head_cassettes: Mapping[str, Cassette],
    *,
    base_label: str = "base",
    head_label: str = "head",
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> PRSummary:
    """Compare two cassette maps and build a suite-level PR summary."""

    base_suite = analyze_suite(
        list(base_cassettes.values()),
        warn_cassette_kb=warn_cassette_kb,
        pricing_overrides=pricing_overrides,
    )
    head_suite = analyze_suite(
        list(head_cassettes.values()),
        warn_cassette_kb=warn_cassette_kb,
        pricing_overrides=pricing_overrides,
    )

    base_names = set(base_cassettes)
    head_names = set(head_cassettes)

    added = tuple(sorted(head_names - base_names))
    removed = tuple(sorted(base_names - head_names))
    changed: list[CassetteDiff] = []
    unchanged: list[str] = []

    for name in sorted(base_names & head_names):
        diff = diff_cassettes(
            base_cassettes[name],
            head_cassettes[name],
            left_label=f"{base_label}:{name}",
            right_label=f"{head_label}:{name}",
            pricing_overrides=pricing_overrides,
        )
        if diff.has_changes:
            changed.append(diff)
        else:
            unchanged.append(name)

    return PRSummary(
        base_label=base_label,
        head_label=head_label,
        base_suite=base_suite,
        head_suite=head_suite,
        added=added,
        removed=removed,
        changed=tuple(changed),
        unchanged=tuple(unchanged),
    )


def format_pr_summary_markdown(summary: PRSummary) -> str:
    """Format a ``PRSummary`` as GitHub-flavored Markdown for PR comments."""

    b = summary.base_suite
    h = summary.head_suite
    cost_delta = h.total_cost_usd - b.total_cost_usd
    lines = [
        "<!-- runlog-pr-summary -->",
        f"## Runlog PR Summary (`{summary.base_label}` -> `{summary.head_label}`)",
        "",
        "| Metric | Base | Head | Delta |",
        "|---|---:|---:|---:|",
        f"| Cases | {b.cases_count} | {h.cases_count} | {h.cases_count - b.cases_count:+d} |",
        f"| Steps | {b.total_steps} | {h.total_steps} | {h.total_steps - b.total_steps:+d} |",
        (
            f"| Tokens | {b.total_tokens} | {h.total_tokens} | "
            f"{h.total_tokens - b.total_tokens:+d} |"
        ),
        (
            f"| Cost (USD) | ${b.total_cost_usd:.4f} | ${h.total_cost_usd:.4f} | "
            f"${cost_delta:+.4f} |"
        ),
        (
            f"| Warnings | {b.total_warnings} | {h.total_warnings} | "
            f"{h.total_warnings - b.total_warnings:+d} |"
        ),
        "",
    ]

    if summary.added:
        lines.append(
            f"**Added cases ({len(summary.added)}):** " + ", ".join(f"`{c}`" for c in summary.added)
        )
    if summary.removed:
        lines.append(
            f"**Removed cases ({len(summary.removed)}):** "
            + ", ".join(f"`{c}`" for c in summary.removed)
        )
    if summary.unchanged:
        lines.append(f"**Unchanged cases:** {len(summary.unchanged)}")

    if summary.changed:
        lines.extend(["", f"### Changed cases ({len(summary.changed)})"])
        for diff in summary.changed:
            case_name = diff.right_insights.case
            lines.extend(
                [
                    "",
                    "<details>",
                    (
                        f"<summary><code>{case_name}</code> — "
                        f"{diff.steps_delta:+d} steps, "
                        f"{diff.input_tokens_delta + diff.output_tokens_delta:+d} tok, "
                        f"${diff.cost_usd_delta:+.4f}</summary>"
                    ),
                    "",
                    format_diff_markdown(diff),
                    "",
                    "</details>",
                ]
            )
    elif not summary.added and not summary.removed:
        lines.extend(["", "No cassette changes detected."])

    warnings = [
        (case.case, finding)
        for case in h.cases
        for finding in case.findings
        if finding.severity == "warning"
    ]
    if warnings:
        lines.extend(["", f"### Behavioral warnings ({len(warnings)})"])
        for case_name, finding in warnings[:15]:
            lines.append(f"- **`{case_name}`** — {finding.title}: {finding.detail}")
        if len(warnings) > 15:
            lines.append(f"- ... and {len(warnings) - 15} more")

    return "\n".join(lines)
