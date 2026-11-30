"""HTML report rendering tests."""

from __future__ import annotations

from runlog.cassette import Cassette, Step, Usage
from runlog.report import render_html, render_suite_html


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
    assert "Insights" in report


def test_report_renders_token_chart_and_suite_overview() -> None:
    cassette = Cassette(case="multi", git_sha="abc1234", input={"q": "hi"}, output="done")
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="plan",
            request_hash="sha256:1",
            request={"model": "gpt-4.1-mini"},
            response={"choices": [{"finish_reason": "length"}]},
            usage=Usage(input_tokens=100, output_tokens=20),
            duration_ms=25.0,
        )
    )
    cassette.add_step(
        Step(
            index=1,
            type="llm",
            name="plan",
            request_hash="sha256:1",
            request={"model": "gpt-4.1-mini"},
            usage=Usage(input_tokens=400, output_tokens=40),
            duration_ms=35.0,
            error="TimeoutError: retry",
        )
    )
    cassette.add_step(
        Step(
            index=2,
            type="tool",
            name="sql",
            request_hash="sha256:2",
            response=[{"n": 1}],
            duration_ms=10.0,
        )
    )
    cassette.recompute_metrics(duration_ms=120.0)

    html = render_html(cassette)
    assert "Token trajectory across LLM turns" in html
    assert "4.0x context growth" in html
    assert "Execution latency breakdown" in html
    assert "TimeoutError: retry" in html
    assert "Case input" in html

    suite_html = render_suite_html([cassette])
    assert "Runlog suite report" in suite_html
    assert "multi" in suite_html
    assert "<code>sql</code>" in suite_html
