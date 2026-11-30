from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from runlog.adapters.gemini import instrument_gemini
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _GeminiUsage:
    prompt_token_count = 30
    candidates_token_count = 15


class _GeminiResponse:
    def __init__(self, text: str) -> None:
        self.text = text
        self.usage_metadata = _GeminiUsage()

    def model_dump(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "candidates": [{"finish_reason": "STOP"}],
            "usage_metadata": {
                "prompt_token_count": 30,
                "candidates_token_count": 15,
            },
        }


class _Models:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def generate_content(self, **kwargs: Any) -> _GeminiResponse:
        if self.fail:
            raise AssertionError("real gemini client was called")
        return _GeminiResponse("hi from gemini")


class _AsyncModels:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def generate_content(self, **kwargs: Any) -> _GeminiResponse:
        if self.fail:
            raise AssertionError("real async gemini client was called")
        return _GeminiResponse("async gemini")


class _Aio:
    def __init__(self, *, fail: bool = False) -> None:
        self.models = _AsyncModels(fail=fail)


class _GeminiClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.models = _Models(fail=fail)
        self.aio = _Aio(fail=fail)
        self.project = "demo-proj"


def test_gemini_sync_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("gemini_sync") as case:
        client = instrument_gemini(_GeminiClient(), case)
        assert client.project == "demo-proj"
        resp = client.models.generate_content(model="gemini-2.5-flash", contents="hello")
        case.assert_snapshot(resp.text)

    rep = RunlogSession(store, mode="replay")
    with rep.case("gemini_sync") as case:
        client = instrument_gemini(_GeminiClient(fail=True), case)
        replayed = client.models.generate_content(model="gemini-2.5-flash", contents="hello")
        assert replayed["text"] == "hi from gemini"
        assert case.insights().total_tokens == 45


def test_gemini_async_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)

    async def run(mode: str, *, fail: bool) -> Any:
        session = RunlogSession(store, mode=mode)  # type: ignore[arg-type]
        with session.case("gemini_async") as case:
            client = instrument_gemini(_GeminiClient(fail=fail), case)
            return await client.aio.models.generate_content(
                model="gemini-2.5-pro", contents="async"
            )

    asyncio.run(run("record", fail=False))
    replayed = asyncio.run(run("replay", fail=True))
    assert replayed["text"] == "async gemini"
