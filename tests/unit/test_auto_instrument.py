from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import runlog
from runlog import RunlogSession, instrument
from runlog.adapters.anthropic import InstrumentedAnthropic
from runlog.adapters.gemini import InstrumentedGemini
from runlog.adapters.http import InstrumentedHttpx, InstrumentedRequests
from runlog.adapters.langchain import InstrumentedChatModel
from runlog.adapters.litellm import InstrumentedLiteLLM
from runlog.adapters.openai import InstrumentedOpenAI
from runlog.adapters.openai_agents import InstrumentedRunner
from runlog.errors import RunlogError
from runlog.judge import JudgeResult
from runlog.storage import CassetteStore


def test_top_level_exports_present() -> None:
    for name in (
        "instrument",
        "instrument_openai",
        "instrument_anthropic",
        "instrument_gemini",
        "instrument_chat_model",
        "instrument_litellm",
        "instrument_agents_runner",
        "instrument_agent",
        "instrument_httpx",
        "instrument_requests",
        "instrument_tool",
    ):
        assert hasattr(runlog, name)


def test_instrument_auto_detects_all_client_shapes(tmp_path: Path) -> None:
    session = RunlogSession(CassetteStore(tmp_path), mode="record")
    with session.case("auto") as case:
        openai_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: None)),
            responses=SimpleNamespace(create=lambda **_: None),
        )
        assert isinstance(instrument(openai_client, case), InstrumentedOpenAI)

        anthropic_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: None))
        assert isinstance(instrument(anthropic_client, case), InstrumentedAnthropic)

        gemini_client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_: None))
        assert isinstance(instrument(gemini_client, case), InstrumentedGemini)

        litellm_client = SimpleNamespace(completion=lambda **_: None, acompletion=lambda **_: None)
        assert isinstance(instrument(litellm_client, case), InstrumentedLiteLLM)

        langchain_model = SimpleNamespace(invoke=lambda *_: None, ainvoke=lambda *_: None)
        assert isinstance(instrument(langchain_model, case), InstrumentedChatModel)

        runner = SimpleNamespace(run=lambda *_: None, run_sync=lambda *_: None)
        assert isinstance(instrument(runner, case), InstrumentedRunner)

        agent = SimpleNamespace(tools=[], handoffs=[], model="gpt-4.1-mini")
        assert instrument(agent, case) is agent

        req_client = SimpleNamespace(request=lambda *_: None)
        assert isinstance(instrument(req_client, case), InstrumentedRequests)

        fake_httpx_cls = type("Client", (), {"request": lambda self, *_: None})
        fake_httpx_cls.__module__ = "httpx._client"
        assert isinstance(instrument(fake_httpx_cls(), case), InstrumentedHttpx)

        wrapped_fn = instrument(lambda x: x + 1, case, name="inc")
        assert wrapped_fn(1) == 2

        with pytest.raises(RunlogError, match="cannot auto-instrument"):
            instrument(object(), case)


def test_assert_semantic_snapshot_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("sem") as case:
        case.llm(name="m", request={"q": "hi"}, call=lambda: "Refunded $10")
    assert rec.assert_semantic_snapshot("Refunded $10") is None

    rep = RunlogSession(store, mode="replay")
    with rep.case("sem") as case:
        case.llm(name="m", request={"q": "hi"}, call=lambda: "unused")

    ok_result = JudgeResult(
        score=0.92,
        reasoning="same meaning",
        model="gpt-4o-mini",
        recorded_output="Refunded $10",
        new_output="The refund was $10.",
        equivalent=True,
        threshold=0.8,
    )
    with patch("runlog.recorder.judge_outputs", return_value=ok_result):
        res = rep.assert_semantic_snapshot("The refund was $10.")
    assert res is ok_result

    bad_result = JudgeResult(
        score=0.2,
        reasoning="wrong number",
        model="gpt-4o-mini",
        recorded_output="Refunded $10",
        new_output="Refunded $99.",
        equivalent=False,
        threshold=0.8,
    )
    with (
        patch("runlog.recorder.judge_outputs", return_value=bad_result),
        pytest.raises(AssertionError, match="semantic snapshot mismatch"),
    ):
        rep.assert_semantic_snapshot("Refunded $99.")
