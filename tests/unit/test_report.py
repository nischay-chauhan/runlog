"""HTML report rendering tests."""

from __future__ import annotations

from runlog.cassette import Cassette, Step
from runlog.report import render_html


def test_report_contains_timeline_and_escapes_html() -> None:
    cassette = Cassette(case="demo")
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="<script>alert(1)</script>",
            request_hash="sha256:x",
            response={"ok": True},
        )
    )
    cassette.output = {"ok": True}

    report = render_html(cassette)

    assert "demo" in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report
    assert "<script>alert(1)</script>" not in report
    assert "Final output" in report
