"""Structural cassette diff tests."""

from __future__ import annotations

from runlog.cassette import Cassette, Step, Usage, hash_request
from runlog.diff import diff_cassettes, format_diff_markdown, format_diff_text


def _make_cassette(case: str, *, prompt: str, extra_tool: bool, answer: str) -> Cassette:
    c = Cassette(case=case, output={"answer": answer})
    req0 = {"model": "gpt-4.1-mini", "prompt": prompt}
    c.add_step(
        Step(
            index=0,
            type="llm",
            name="planner",
            request_hash=hash_request(req0),
            request=req0,
            response={"sql": "SELECT 1"},
            usage=Usage(input_tokens=100, output_tokens=20, cost_usd=0.001),
            duration_ms=50.0,
        )
    )
    idx = 1
    if extra_tool:
        req_t = {"query": "SELECT 1"}
        c.add_step(
            Step(
                index=idx,
                type="tool",
                name="run_sql",
                request_hash=hash_request(req_t),
                request=req_t,
                response=[{"n": 1}],
                duration_ms=15.0,
            )
        )
        idx += 1
    req_last = {"model": "gpt-4.1-mini", "prompt": "answer"}
    c.add_step(
        Step(
            index=idx,
            type="llm",
            name="responder",
            request_hash=hash_request(req_last),
            request=req_last,
            response={"answer": answer},
            usage=Usage(input_tokens=200, output_tokens=30, cost_usd=0.002),
            duration_ms=40.0,
        )
    )
    c.recompute_metrics()
    return c


def test_diff_detects_added_step_request_change_and_output_change() -> None:
    baseline = _make_cassette("baseline", prompt="v1", extra_tool=False, answer="old")
    current = _make_cassette("current", prompt="v2", extra_tool=True, answer="new")

    diff = diff_cassettes(baseline, current)
    assert diff.has_changes is True
    assert diff.steps_delta == 1
    assert diff.tool_steps_delta == 1
    assert diff.output_changed is True
    statuses = [s.status for s in diff.steps]
    assert statuses == ["request_changed", "added", "response_changed"]

    text = format_diff_text(diff)
    assert "diff: baseline -> current" in text
    assert "Added tool step #1: run_sql" in text
    assert "output diff:" in text

    md = format_diff_markdown(diff)
    assert "### Runlog diff:" in md
    assert "| Steps | 2 | 3 | +1 |" in md
    assert "```diff" in md


def test_diff_identical_cassettes_has_no_changes() -> None:
    c1 = _make_cassette("same", prompt="v1", extra_tool=True, answer="ok")
    c2 = _make_cassette("same", prompt="v1", extra_tool=True, answer="ok")

    diff = diff_cassettes(c1, c2)
    assert diff.has_changes is False
    assert diff.steps_delta == 0
    assert diff.summary == ("No behavioral or output differences detected",)
