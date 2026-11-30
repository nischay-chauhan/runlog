"""CLI tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from runlog.cassette import Cassette, Step, Usage
from runlog.cli import main
from runlog.storage import CassetteStore


def _write_cassette(store: CassetteStore) -> None:
    cassette = Cassette(case="demo")
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="fake",
            request_hash="sha256:x",
            request={"prompt": "hi"},
            response={"text": "hello"},
            usage=Usage(input_tokens=10, output_tokens=5, cost_usd=0.002),
            duration_ms=12.0,
        )
    )
    cassette.output = {"text": "hello"}
    cassette.recompute_metrics()
    store.save(cassette)


def test_list_and_show(store: CassetteStore, capsys: pytest.CaptureFixture[str]) -> None:
    _write_cassette(store)

    assert main(["list", "--dir", str(store.root)]) == 0
    listing = capsys.readouterr().out
    assert "demo" in listing
    assert "1 steps" in listing

    assert main(["show", "demo", "--dir", str(store.root)]) == 0
    timeline = capsys.readouterr().out
    assert "#0" in timeline
    assert "fake" in timeline
    assert "10->5 tok" in timeline
    assert "hello" in timeline


def test_show_json(store: CassetteStore, capsys: pytest.CaptureFixture[str]) -> None:
    _write_cassette(store)

    assert main(["show", "demo", "--dir", str(store.root), "--json"]) == 0
    assert '"case": "demo"' in capsys.readouterr().out


def test_report_writes_html(store: CassetteStore, tmp_path: Path) -> None:
    _write_cassette(store)
    destination = tmp_path / "report.html"

    assert (
        main(
            [
                "report",
                "demo",
                "--dir",
                str(store.root),
                "--out",
                str(destination),
            ]
        )
        == 0
    )
    html = destination.read_text(encoding="utf-8")
    assert "demo" in html
    assert "fake" in html


def test_missing_cassette_returns_error(
    store: CassetteStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["show", "missing", "--dir", str(store.root)]) == 1
    assert "no cassette" in capsys.readouterr().err


def test_insights_diff_and_suite_report_cli(
    store: CassetteStore, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_cassette(store)
    second = Cassette(case="demo_v2", output={"text": "updated"})
    second.add_step(
        Step(
            index=0,
            type="llm",
            name="fake",
            request_hash="sha256:y",
            request={"prompt": "hi v2"},
            response={"text": "updated"},
            usage=Usage(input_tokens=20, output_tokens=8, cost_usd=0.004),
            duration_ms=15.0,
        )
    )
    second.recompute_metrics()
    store.save(second)

    assert main(["insights", "--dir", str(store.root)]) == 0
    suite_out = capsys.readouterr().out
    assert "cases: 2" in suite_out

    assert main(["insights", "demo", "--dir", str(store.root), "--json"]) == 0
    assert '"case": "demo"' in capsys.readouterr().out

    assert (
        main(
            [
                "diff",
                "demo",
                "demo_v2",
                "--dir",
                str(store.root),
                "--format",
                "markdown",
                "--exit-code",
            ]
        )
        == 1
    )
    diff_out = capsys.readouterr().out
    assert "### Runlog diff:" in diff_out
    assert "Final output changed" in diff_out

    suite_html = tmp_path / "suite.html"
    assert main(["report", "--all", "--dir", str(store.root), "--out", str(suite_html)]) == 0
    html_text = suite_html.read_text(encoding="utf-8")
    assert "Runlog suite report" in html_text
    assert "demo_v2" in html_text

    # list --json, insights text, diff text & json, and file-path diff
    assert main(["list", "--dir", str(store.root), "--json"]) == 0
    assert '"cases_count": 2' in capsys.readouterr().out

    assert main(["insights", "demo", "--dir", str(store.root)]) == 0
    assert "case: demo" in capsys.readouterr().out

    assert main(["diff", "demo", "demo_v2", "--dir", str(store.root)]) == 0
    assert "diff: demo -> demo_v2" in capsys.readouterr().out

    p1 = store.path_for("demo")
    p2 = store.path_for("demo_v2")
    assert main(["diff", str(p1), str(p2), "--format", "json"]) == 0
    assert '"has_changes": true' in capsys.readouterr().out

    assert main(["report", "--dir", str(store.root)]) == 1
    assert "specify a CASE name" in capsys.readouterr().err


def test_empty_store_list_and_insights(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = tmp_path / "empty"
    assert main(["list", "--dir", str(empty)]) == 0
    assert "no cassettes" in capsys.readouterr().out

    assert main(["list", "--dir", str(empty), "--json"]) == 0
    assert capsys.readouterr().out.strip() == "[]"

    assert main(["insights", "--dir", str(empty)]) == 0
    assert "no cassettes" in capsys.readouterr().out

    assert main(["insights", "--dir", str(empty), "--json"]) == 0
    assert '"cases_count": 0' in capsys.readouterr().out


def test_show_displays_metadata_errors_and_insights(
    store: CassetteStore, capsys: pytest.CaptureFixture[str]
) -> None:
    c = Cassette(case="rich", git_sha="abc1234")
    c.add_step(
        Step(
            index=0,
            type="llm",
            name="planner",
            request_hash="sha256:1",
            request={"model": "gpt-4.1-mini"},
            response={"choices": [{"finish_reason": "length"}]},
            usage=Usage(input_tokens=100, output_tokens=50),
            duration_ms=20.0,
        )
    )
    c.add_step(
        Step(
            index=1,
            type="llm",
            name="planner",
            request_hash="sha256:1",
            request={"model": "gpt-4.1-mini"},
            response={"choices": [{"finish_reason": "stop"}]},
            usage=Usage(input_tokens=300, output_tokens=20),
            duration_ms=20.0,
            error="TimeoutError: retry",
        )
    )
    c.recompute_metrics(duration_ms=100.0)
    store.save(c)

    assert main(["show", "rich", "--dir", str(store.root)]) == 0
    out = capsys.readouterr().out
    assert "git_sha: abc1234" in out
    assert "context_growth: 3.0x" in out
    assert "dup:#0" in out
    assert "error: TimeoutError: retry" in out
    assert "insights:" in out
