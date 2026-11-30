"""Behavioral, cost, latency, and payload insights tests."""

from __future__ import annotations

from runlog.cassette import Cassette, Step, Usage, hash_request
from runlog.insights import analyze_cassette, analyze_suite


def test_insights_detects_context_bloat_duplicates_truncation_and_overhead() -> None:
    cassette = Cassette(case="bloat_case", input={"q": "help"})
    sys_msg = {"role": "system", "content": "You are a helpful agent."}

    # Step 0: first LLM turn
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="planner",
            request_hash="sha256:0",
            request={
                "model": "gpt-4.1-mini",
                "messages": [sys_msg, {"role": "user", "content": "hi"}],
            },
            response={
                "choices": [{"finish_reason": "stop", "message": {"content": "call search"}}]
            },
            usage=Usage(input_tokens=100, output_tokens=20),
            duration_ms=10.0,
        )
    )
    # Step 1: heavy tool output
    req1 = {"query": "docs"}
    cassette.add_step(
        Step(
            index=1,
            type="tool",
            name="search_docs",
            request_hash=hash_request(req1),
            request=req1,
            response={"text": "x" * 5000},
            duration_ms=20.0,
        )
    )
    # Step 2: duplicate identical tool call
    cassette.add_step(
        Step(
            index=2,
            type="tool",
            name="search_docs",
            request_hash=hash_request(req1),
            request=req1,
            response={"text": "x" * 5000},
            duration_ms=20.0,
        )
    )
    # Step 3: second LLM turn with big context jump + truncated output
    cassette.add_step(
        Step(
            index=3,
            type="llm",
            name="responder",
            request_hash="sha256:3",
            request={
                "model": "gpt-4.1-mini",
                "messages": [sys_msg, {"role": "user", "content": "x" * 2000}],
            },
            response={"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]},
            usage=Usage(input_tokens=1200, output_tokens=300),
            duration_ms=15.0,
        )
    )
    # Step 4: third LLM turn with repeated system prompt and redacted secret
    cassette.add_step(
        Step(
            index=4,
            type="llm",
            name="finalizer",
            request_hash="sha256:4",
            request={
                "model": "gpt-4.1-mini",
                "api_key": "[REDACTED]",
                "messages": [sys_msg, {"role": "user", "content": "finish"}],
            },
            response={"choices": [{"finish_reason": "stop", "message": {"content": "done"}}]},
            usage=Usage(input_tokens=1300, output_tokens=30),
            duration_ms=10.0,
        )
    )
    # High wall-clock overhead (total 200 ms vs 75 ms steps)
    cassette.recompute_metrics(duration_ms=200.0)

    insights = analyze_cassette(cassette, warn_cassette_kb=4)
    codes = {f.code for f in insights.findings}

    assert insights.cost_is_estimated is True
    assert insights.effective_cost_usd > 0.0
    assert insights.context_growth_factor == 13.0
    assert insights.redactions_count == 1
    assert insights.steps[2].duplicate_of == 1
    assert "duplicate_call" in codes
    assert "context_bloat" in codes
    assert "truncated_output" in codes
    assert "repeated_system_prompt" in codes
    assert "high_overhead" in codes
    assert "oversized_cassette" in codes
    assert "missing_snapshot" in codes
    assert "redactions_applied" in codes

    bloat = next(f for f in insights.findings if f.code == "context_bloat")
    assert "search_docs" in bloat.detail


def test_suite_insights_aggregates_tools_and_cases() -> None:
    c1 = Cassette(case="case_a", output="ok")
    c1.add_step(
        Step(
            index=0,
            type="tool",
            name="run_sql",
            request_hash="sha256:1",
            response=[{"a": 1}],
            duration_ms=80.0,
        )
    )
    c1.recompute_metrics(duration_ms=80.0)

    c2 = Cassette(case="case_b", output="ok")
    c2.add_step(
        Step(
            index=0,
            type="tool",
            name="run_sql",
            request_hash="sha256:2",
            response=[{"b": 2}],
            duration_ms=20.0,
        )
    )
    c2.add_step(
        Step(
            index=1,
            type="llm",
            name="responder",
            request_hash="sha256:3",
            request={"model": "gpt-4.1-mini"},
            usage=Usage(input_tokens=500, output_tokens=100),
            duration_ms=10.0,
        )
    )
    c2.recompute_metrics(duration_ms=30.0)

    suite = analyze_suite([c1, c2])
    assert suite.cases_count == 2
    assert suite.total_steps == 3
    assert suite.total_tokens == 600
    assert suite.tools[0].name == "run_sql"
    assert suite.tools[0].calls == 2
    assert suite.tools[0].avg_duration_ms == 50.0
    assert suite.models_used == ("gpt-4.1-mini",)
