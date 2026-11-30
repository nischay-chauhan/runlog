from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from runlog.adapters.litellm import instrument_litellm
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _Usage:
    prompt_tokens = 20
    completion_tokens = 8


class _ModelResponse:
    def __init__(self, content: str) -> None:
        self.content = content
        self.usage = _Usage()
        self._hidden_params = {"response_cost": 0.00042}

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": "chatcmpl-lite",
            "model": "anthropic/claude-3-5-sonnet",
            "choices": [{"message": {"role": "assistant", "content": self.content}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8},
        }


class _FakeLiteLLM:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.drop_params = True

    def completion(self, **kwargs: Any) -> _ModelResponse:
        if self.fail:
            raise AssertionError("real litellm.completion was called")
        return _ModelResponse("lite reply")

    async def acompletion(self, **kwargs: Any) -> _ModelResponse:
        if self.fail:
            raise AssertionError("real litellm.acompletion was called")
        return _ModelResponse("async lite reply")


def test_litellm_sync_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("lite_sync") as case:
        llm = instrument_litellm(_FakeLiteLLM(), case)
        assert llm.drop_params is True
        resp = llm.completion(
            model="anthropic/claude-3-5-sonnet",
            messages=[{"role": "user", "content": "hi"}],
        )
        case.assert_snapshot(resp.model_dump()["choices"][0]["message"]["content"])

    rep = RunlogSession(store, mode="replay")
    with rep.case("lite_sync") as case:
        llm = instrument_litellm(_FakeLiteLLM(fail=True), case)
        replayed = llm.completion(
            model="anthropic/claude-3-5-sonnet",
            messages=[{"role": "user", "content": "hi"}],
        )
        assert replayed["choices"][0]["message"]["content"] == "lite reply"
        assert case.insights().recorded_cost_usd == 0.00042


def test_litellm_async_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)

    async def run(mode: str, *, fail: bool) -> Any:
        session = RunlogSession(store, mode=mode)  # type: ignore[arg-type]
        with session.case("lite_async") as case:
            llm = instrument_litellm(_FakeLiteLLM(fail=fail), case)
            return await llm.acompletion(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": "ping"}],
            )

    asyncio.run(run("record", fail=False))
    replayed = asyncio.run(run("replay", fail=True))
    assert replayed["choices"][0]["message"]["content"] == "async lite reply"
