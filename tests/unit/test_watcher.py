from __future__ import annotations

import builtins
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from runlog.cassette import Cassette, Step, Usage, hash_request
from runlog.cli import main
from runlog.errors import RunlogError
from runlog.insights import analyze_cassette
from runlog.storage import CassetteStore
from runlog.watcher import _format_event_line, _load_safe, watch


def _clean_cassette(case: str = "demo") -> Cassette:
    c = Cassette(case=case, output="ok")
    c.add_step(
        Step(
            index=0,
            type="llm",
            name="chat",
            request_hash=hash_request({"p": "hi"}),
            request={"p": "hi"},
            response={"text": "ok"},
            usage=Usage(input_tokens=10, output_tokens=5, cost_usd=0.0001),
            duration_ms=5.0,
        )
    )
    c.recompute_metrics(duration_ms=5.0)
    return c


def _warn_cassette(case: str = "demo") -> Cassette:
    c = Cassette(case=case, output="ok")
    req = {"p": "same"}
    h = hash_request(req)
    for idx in (0, 1):
        c.add_step(
            Step(
                index=idx,
                type="tool",
                name="search",
                request_hash=h,
                request=req,
                response={"rows": []},
                duration_ms=1.0,
            )
        )
    c.recompute_metrics(duration_ms=2.0)
    return c


def test_format_event_line_no_warnings() -> None:
    insights = analyze_cassette(_clean_cassette("refund"))
    line = _format_event_line(insights, prev=None)
    assert "refund" in line
    assert "15 tok" in line
    assert "$0.0001" in line
    assert "no warnings" in line


def test_format_event_line_with_warnings() -> None:
    insights = analyze_cassette(_warn_cassette("loop"))
    line = _format_event_line(insights, prev=insights)
    assert "WARN" in line
    assert "duplicate_call" in line


def test_format_event_line_shows_new_warning() -> None:
    prev = analyze_cassette(_clean_cassette("loop"))
    curr = analyze_cassette(_warn_cassette("loop"))
    line = _format_event_line(curr, prev=prev)
    assert "WARN new:" in line


def test_format_event_line_resolved_warning() -> None:
    prev = analyze_cassette(_warn_cassette("loop"))
    curr = analyze_cassette(_clean_cassette("loop"))
    line = _format_event_line(curr, prev=prev)
    assert "resolved" in line


def test_load_safe_returns_none_on_bad_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert _load_safe(bad) is None


def test_load_safe_returns_cassette(tmp_path: Path) -> None:
    path = CassetteStore(tmp_path).save(_clean_cassette("valid"))
    loaded = _load_safe(path)
    assert loaded is not None
    assert loaded.case == "valid"


def test_watch_missing_watchfiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def blocked_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "watchfiles":
            raise ModuleNotFoundError("no watchfiles")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "watchfiles", raising=False)
    monkeypatch.setattr(builtins, "__import__", blocked_import)
    with pytest.raises(RunlogError, match="watchfiles package required"):
        watch(tmp_path)


def test_watch_processes_change_event(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = CassetteStore(tmp_path).save(_clean_cassette("watched"))
    ignored = tmp_path / "notes.txt"
    ignored.write_text("ignore", encoding="utf-8")

    fake_watchfiles = SimpleNamespace(
        watch=lambda *_a, **_kw: iter([{(1, str(ignored)), (1, str(path))}])
    )
    with patch.dict(sys.modules, {"watchfiles": fake_watchfiles}):
        watch(tmp_path)
    out = capsys.readouterr().out
    assert "watching" in out
    assert "watched" in out
    assert "no warnings" in out


def test_cli_watch_invokes_watch(tmp_path: Path) -> None:
    with patch("runlog.cli.watch") as mocked:
        code = main(["watch", "--dir", str(tmp_path)])
    assert code == 0
    mocked.assert_called_once()
