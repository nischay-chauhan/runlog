"""End-to-end demo of the OpenAI adapter, recorded offline."""

from __future__ import annotations

import pytest

pytest.importorskip("openai")

from agent import DemoOpenAI, answer


def test_refund_question(runlog):
    with runlog.case("refund_question") as case:
        result = answer(
            "How much did we refund in November 2026?",
            case,
            DemoOpenAI(),
        )

    runlog.assert_snapshot(result)
