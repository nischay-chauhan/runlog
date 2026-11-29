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
