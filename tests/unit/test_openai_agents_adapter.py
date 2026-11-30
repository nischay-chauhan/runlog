from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from runlog.adapters.openai_agents import instrument_agents_runner
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _Tool:
    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self.fail = fail

    async def on_invoke_tool(self, ctx: Any, input_json: str) -> str:
        if self.fail:
            raise AssertionError("real tool was called")
        return f"tool-result:{input_json}"


class _Usage:
    input_tokens = 18
    output_tokens = 9


class _ModelResponse:
    def __init__(self, content: str) -> None:
        self.content = content
        self.usage = _Usage()

    def model_dump(self) -> dict[str, Any]:
        return {"content": self.content, "usage": {"input_tokens": 18, "output_tokens": 9}}


class _FakeModel:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def get_response(self, **kwargs: Any) -> _ModelResponse:
        if self.fail:
            raise AssertionError("real model was called")
        return _ModelResponse("final-answer")


class _FakeAgent:
    def __init__(self, *, fail: bool = False) -> None:
        self.name = "triage"
        self.model = _FakeModel(fail=fail)
        self.tools = [_Tool("lookup_order", fail=fail)]
        self.handoffs: list[Any] = []


class _FakeRunner:
    async def run(self, starting_agent: _FakeAgent, input: str) -> dict[str, Any]:
        tool_out = await starting_agent.tools[0].on_invoke_tool(None, '{"id": 1}')
        model_out = await starting_agent.model.get_response(input=input, tool=tool_out)
        text = model_out["content"] if isinstance(model_out, dict) else model_out.content
        return {"tool": tool_out, "output": text}

    def run_sync(self, starting_agent: _FakeAgent, input: str) -> dict[str, Any]:
        return asyncio.run(self.run(starting_agent, input))


def test_openai_agents_runner_records_and_replays_multi_step_trace(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)

    async def run_once(mode: str, *, fail: bool) -> dict[str, Any]:
        session = RunlogSession(store, mode=mode)  # type: ignore[arg-type]
        with session.case("agents_trace") as case:
            runner = instrument_agents_runner(_FakeRunner(), case)
            agent = _FakeAgent(fail=fail)
            res = await runner.run(agent, "Where is order 1?")
            case.assert_snapshot(res)
            return res

    recorded = asyncio.run(run_once("record", fail=False))
    replayed = asyncio.run(run_once("replay", fail=True))
    assert recorded == replayed

    cassette = store.load("agents_trace")
    assert [s.type for s in cassette.steps] == ["tool", "llm"]
    assert cassette.steps[0].name == "openai_agents.tool.lookup_order"
    assert cassette.steps[1].name == "openai_agents.model"
    assert cassette.input == "Where is order 1?"


def test_openai_agents_runner_sync(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("agents_sync") as case:
        runner = instrument_agents_runner(_FakeRunner(), case)
        result = runner.run_sync(_FakeAgent(), "check")
        assert result["output"] == "final-answer"

    rep = RunlogSession(store, mode="replay")
    with rep.case("agents_sync") as case:
        runner = instrument_agents_runner(_FakeRunner(), case)
        result = runner.run_sync(_FakeAgent(fail=True), "check")
        assert result["output"] == "final-answer"
