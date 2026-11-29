"""Regression test for the example SQL agent."""

from __future__ import annotations

from agent import answer


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        result = answer("How much did we refund in November 2026?", case)

    runlog.assert_snapshot(result)
