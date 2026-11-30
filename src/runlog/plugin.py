"""Pytest plugin: the ``runlog`` fixture and record/replay flags."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from runlog.config import Mode, load_config
from runlog.errors import ConfigError
from runlog.recorder import CaseRunRecord, RunlogSession
from runlog.storage import CassetteStore

_FLAGS: dict[str, Mode] = {
    "runlog_record": "record",
    "runlog_replay": "replay",
    "runlog_update": "update",
}
_RECORDS_KEY = pytest.StashKey[list[CaseRunRecord]]()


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
    config.stash[_RECORDS_KEY] = []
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
    session = RunlogSession(
        CassetteStore(config.cassette_dir),
        mode=config.mode,
        strict=config.strict,
        redact=config.redact,
        pricing=config.pricing_map(),
        max_cassette_kb=config.max_cassette_kb,
        warn_cassette_kb=config.warn_cassette_kb,
        history_limit=config.history_limit,
    )
    records = pytestconfig.stash.get(_RECORDS_KEY, None)
    if records is not None:
        session.records = records
    return session


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    """Print a concise Runlog behavioral and savings summary when cases ran."""

    del exitstatus
    records = config.stash.get(_RECORDS_KEY, [])
    if not records:
        return

    passed = [r for r in records if r.ok]
    failed = [r for r in records if not r.ok]
    replayed = [r for r in passed if r.mode == "replay" and r.insights is not None]
    recorded = [r for r in passed if r.mode in ("record", "update") and r.insights is not None]

    terminalreporter.write_sep("-", "runlog summary")
    terminalreporter.write_line(
        f"cases: {len(passed)} passed ({len(replayed)} replayed, {len(recorded)} recorded), "
        f"{len(failed)} failed"
    )

    if replayed:
        saved_cost = sum(r.insights.effective_cost_usd for r in replayed if r.insights is not None)
        saved_ms = sum(r.insights.total_duration_ms for r in replayed if r.insights is not None)
        saved_tokens = sum(r.insights.total_tokens for r in replayed if r.insights is not None)
        terminalreporter.write_line(
            f"offline replay: {saved_tokens} tokens, ~${saved_cost:.4f}, "
            f"{saved_ms / 1000:.2f}s recorded API/tool time avoided"
        )

    warnings: list[str] = []
    for record in passed:
        if record.insights is None:
            continue
        for finding in record.insights.findings:
            if finding.severity == "warning":
                warnings.append(f"  - {record.case}: {finding.title}")
    if warnings:
        terminalreporter.write_line(f"insights warnings ({len(warnings)}):")
        for line in warnings[:8]:
            terminalreporter.write_line(line)
        if len(warnings) > 8:
            terminalreporter.write_line(f"  ... (+{len(warnings) - 8} more)")
