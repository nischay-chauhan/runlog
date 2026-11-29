"""Shared fixtures for Runlog's tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from runlog.storage import CassetteStore


@pytest.fixture
def store(tmp_path: Path) -> CassetteStore:
    """A cassette store rooted in a temporary directory."""

    return CassetteStore(tmp_path / "cassettes")
