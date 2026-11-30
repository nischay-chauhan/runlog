"""Runlog: pytest for AI agents.

Record an agent run once, replay it deterministically in CI, and fail when
behavior changes unexpectedly.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from runlog.cassette import Cassette, Metrics, Step, Usage
from runlog.diff import CassetteDiff, StepDiff, diff_cassettes
from runlog.insights import (
    CaseInsights,
    InsightFinding,
    StepInsight,
    SuiteInsights,
    analyze_cassette,
    analyze_suite,
)
from runlog.pricing import ModelPricing
from runlog.recorder import Case, RunlogSession
from runlog.tools import instrument_tool

try:
    __version__ = version("runlog-dev")
except PackageNotFoundError:  # pragma: no cover - source tree without metadata
    __version__ = "0.0.0"

__all__ = [
    "Case",
    "CaseInsights",
    "Cassette",
    "CassetteDiff",
    "InsightFinding",
    "Metrics",
    "ModelPricing",
    "RunlogSession",
    "Step",
    "StepDiff",
    "StepInsight",
    "SuiteInsights",
    "Usage",
    "__version__",
    "analyze_cassette",
    "analyze_suite",
    "diff_cassettes",
    "instrument_tool",
]
