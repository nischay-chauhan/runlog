from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from runlog.adapters.anthropic import instrument_anthropic
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _Usage:
    input_tokens = 25
    output_tokens = 12


class _Message:
    def __init__(self, text: str) -> None:
        self.text = text
        self.usage = _Usage()

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": "msg-test",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-4-20250514",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": self.text}],
            "usage": {"input_tokens": 25, "output_tokens": 12},
        }


class _Messages:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _Message:
        if self.fail:
            raise AssertionError("real anthropic client was called")
        self.calls.append(kwargs)
        return _Message("hi from claude")


class _AsyncMessages:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def create(self, **kwargs: Any) -> _Message:
        if self.fail:
            raise AssertionError("real async anthropic client was called")
        return _Message("async claude")


class _Client:
    def __init__(self, *, async_mode: bool = False, fail: bool = False) -> None:
        self.messages: Any = _AsyncMessages(fail=fail) if async_mode else _Messages(fail=fail)
        self.extra_attr = "kept"


def test_anthropic_sync_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("claude_sync") as case:
        client = instrument_anthropic(_Client(), case)
        assert client.extra_attr == "kept"
        msg = client.messages.create(
            model="claude-sonnet-4",
            max_tokens=100,
            messages=[{"role": "user", "content": "hi"}],
        )
        case.assert_snapshot(msg.model_dump()["content"][0]["text"])

    rep = RunlogSession(store, mode="replay")
    with rep.case("claude_sync") as case:
        client = instrument_anthropic(_Client(fail=True), case)
        replayed = client.messages.create(
            model="claude-sonnet-4",
            max_tokens=100,
            messages=[{"role": "user", "content": "hi"}],
        )
        assert replayed["content"][0]["text"] == "hi from claude"
        insights = case.insights()
        assert insights.total_input_tokens == 25
        assert insights.total_output_tokens == 12


def test_anthropic_async_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)

    async def run(mode: str, *, fail: bool) -> Any:
        session = RunlogSession(store, mode=mode)  # type: ignore[arg-type]
        with session.case("claude_async") as case:
            client = instrument_anthropic(_Client(async_mode=True, fail=fail), case)
            return await client.messages.create(
                model="claude-3-5-haiku",
                max_tokens=50,
                messages=[{"role": "user", "content": "ping"}],
            )

    asyncio.run(run("record", fail=False))
    replayed = asyncio.run(run("replay", fail=True))
    assert replayed["content"][0]["text"] == "async claude"
