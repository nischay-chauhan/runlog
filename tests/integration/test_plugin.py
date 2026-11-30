"""End-to-end tests for the pytest plugin."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_record_then_replay(pytester: pytest.Pytester, tmp_path: Path) -> None:
    cassette_dir = tmp_path / "cassettes"
    pytester.makepyfile(
        test_agent="""
        def test_agent(runlog):
            with runlog.case("demo") as case:
                value = case.llm(
                    name="fake",
                    request={"prompt": "hi"},
                    call=lambda: {"text": "hello"},
                )
            runlog.assert_snapshot(value)
        """
    )

    recorded = pytester.runpytest("--runlog-record", "--runlog-dir", str(cassette_dir))
    recorded.assert_outcomes(passed=1)
    assert (cassette_dir / "demo.json").is_file()

    pytester.makepyfile(
        test_agent="""
        def test_agent(runlog):
            def boom():
                raise AssertionError("the real LLM was called during replay")

            with runlog.case("demo") as case:
                value = case.llm(name="fake", request={"prompt": "hi"}, call=boom)
            runlog.assert_snapshot(value)
        """
    )

    replayed = pytester.runpytest("--runlog-replay", "--runlog-dir", str(cassette_dir))
    replayed.assert_outcomes(passed=1)
    replayed.stdout.fnmatch_lines(["*runlog summary*", "*1 replayed*", "*offline replay:*"])


def test_conflicting_flags_are_a_usage_error(pytester: pytest.Pytester) -> None:
    result = pytester.runpytest("--runlog-record", "--runlog-replay")

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*choose only one*"])


def test_fixture_requires_a_mode(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_agent="""
        def test_agent(runlog):
            with runlog.case("demo"):
                pass
        """
    )

    result = pytester.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*Runlog is disabled*"])


def test_terminal_summary_prints_insights_warnings(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    cassette_dir = tmp_path / "cassettes"
    pytester.makepyfile(
        test_warn="""
        def test_warn(runlog):
            with runlog.case("warn_case") as case:
                case.tool(name="sql", args={"q": 1}, call=lambda: [1])
                case.tool(name="sql", args={"q": 1}, call=lambda: [1])
        """
    )
    recorded = pytester.runpytest("--runlog-record", "--runlog-dir", str(cassette_dir))
    recorded.assert_outcomes(passed=1)
    recorded.stdout.fnmatch_lines(
        ["*runlog summary*", "*1 recorded*", "*insights warnings*", "*Duplicate tool call*"]
    )
