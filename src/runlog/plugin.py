"""Pytest plugin: the ``runlog`` fixture and record/replay flags."""

from __future__ import annotations

from pathlib import Path

import pytest

from runlog.config import Mode, load_config
from runlog.errors import ConfigError
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore

_FLAGS: dict[str, Mode] = {
    "runlog_record": "record",
    "runlog_replay": "replay",
    "runlog_update": "update",
}


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register Runlog command-line options."""

    group = parser.getgroup("runlog", "Runlog agent regression testing")
    group.addoption(
        "--runlog-record",
        action="store_true",
        help="Record agent calls into cassettes.",
    )
    group.addoption(
        "--runlog-replay",
        action="store_true",
        help="Replay agent calls from cassettes without network access.",
    )
    group.addoption(
        "--runlog-update",
        action="store_true",
        help="Re-record cassettes, replacing existing ones.",
    )
    group.addoption(
        "--runlog-dir",
        metavar="PATH",
        default=None,
        help="Directory containing cassette JSON files.",
    )
    group.addoption(
        "--runlog-no-strict",
        action="store_true",
        help="Do not fail when a replay uses fewer steps than recorded.",
    )


def _selected_mode(config: pytest.Config) -> Mode | None:
    selected = [mode for option, mode in _FLAGS.items() if config.getoption(option)]
    if len(selected) > 1:
        raise pytest.UsageError(
            "choose only one of --runlog-record, --runlog-replay, --runlog-update"
        )
    return selected[0] if selected else None


def pytest_configure(config: pytest.Config) -> None:
    """Validate flags early and register the marker."""

    config.addinivalue_line("markers", "runlog: mark a test as a Runlog agent regression case")
    _selected_mode(config)


@pytest.fixture
def runlog(pytestconfig: pytest.Config) -> RunlogSession:
    """Provide a Runlog session configured from flags, env, and pyproject."""

    mode = _selected_mode(pytestconfig)
    try:
        config = load_config(
            Path(pytestconfig.rootpath),
            mode=mode,
            cassette_dir=pytestconfig.getoption("runlog_dir"),
            strict=False if pytestconfig.getoption("runlog_no_strict") else None,
        )
    except ConfigError as exc:
        raise pytest.UsageError(str(exc)) from exc
    return RunlogSession(
        CassetteStore(config.cassette_dir),
        mode=config.mode,
        strict=config.strict,
        redact=config.redact,
    )
