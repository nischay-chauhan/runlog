"""Runlog: pytest for AI agents.

Record an agent run once, replay it deterministically in CI, and fail when
behavior changes unexpectedly.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from runlog.adapters import (
    instrument,
    instrument_agent,
    instrument_agents_runner,
    instrument_anthropic,
    instrument_chat_model,
    instrument_gemini,
    instrument_httpx,
    instrument_litellm,
    instrument_openai,
    instrument_requests,
    instrument_tool,
)
from runlog.cassette import Cassette, Metrics, Step, Usage
from runlog.diff import CassetteDiff, StepDiff, diff_cassettes
from runlog.history import HistoryEntry, HistoryStore
from runlog.insights import (
    CaseInsights,
    InsightFinding,
    StepInsight,
    SuiteInsights,
    analyze_cassette,
    analyze_suite,
)
from runlog.judge import JudgeResult, judge_outputs
from runlog.pr_summary import PRSummary, build_pr_summary, format_pr_summary_markdown
from runlog.pricing import ModelPricing
from runlog.recorder import Case, RunlogSession
from runlog.watcher import watch

try:
    __version__ = version("runlog-dev")
except PackageNotFoundError:  # pragma: no cover - source tree without metadata
    __version__ = "0.0.0"

__all__ = [
    "Case",
    "CaseInsights",
    "Cassette",
    "CassetteDiff",
    "HistoryEntry",
    "HistoryStore",
    "InsightFinding",
    "JudgeResult",
    "Metrics",
    "ModelPricing",
    "PRSummary",
    "RunlogSession",
    "Step",
    "StepDiff",
    "StepInsight",
    "SuiteInsights",
    "Usage",
    "__version__",
    "analyze_cassette",
    "analyze_suite",
    "build_pr_summary",
    "diff_cassettes",
    "format_pr_summary_markdown",
    "instrument",
    "instrument_agent",
    "instrument_agents_runner",
    "instrument_anthropic",
    "instrument_chat_model",
    "instrument_gemini",
    "instrument_httpx",
    "instrument_litellm",
    "instrument_openai",
    "instrument_requests",
    "instrument_tool",
    "judge_outputs",
    "watch",
]
