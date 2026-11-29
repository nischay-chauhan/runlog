"""Runlog: pytest for AI agents.

Record an agent run once, replay it deterministically in CI, and fail when
behavior changes unexpectedly.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from runlog.cassette import Cassette, Metrics, Step, Usage
from runlog.recorder import Case, RunlogSession

try:
    __version__ = version("runlog-dev")
except PackageNotFoundError:  # pragma: no cover - source tree without metadata
    __version__ = "0.0.0"

__all__ = [
    "Case",
    "Cassette",
    "Metrics",
    "RunlogSession",
    "Step",
    "Usage",
    "__version__",
]
