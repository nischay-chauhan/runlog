from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from runlog.adapters.http import ReplayedHTTPResponse, instrument_httpx, instrument_requests
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _FakeHTTPResponse:
    def __init__(self, status_code: int, payload: dict[str, Any], url: str) -> None:
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(payload)
        self.url = url


class _FakeRequestsSession:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def request(self, method: str, url: str, **kwargs: Any) -> _FakeHTTPResponse:
        if self.fail:
            raise AssertionError("real requests session was called")
        return _FakeHTTPResponse(200, {"ok": True, "method": method}, url)


class _FakeAsyncHttpxClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def request(self, method: str, url: str, **kwargs: Any) -> _FakeHTTPResponse:
        if self.fail:
            raise AssertionError("real httpx AsyncClient was called")
        return _FakeHTTPResponse(201, {"created": True}, url)


def test_requests_middleware_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    rec = RunlogSession(store, mode="record")
    with rec.case("http_req") as case:
        session = instrument_requests(_FakeRequestsSession(), case)
        resp = session.get("https://api.example.test/items", params={"limit": 5})
        assert resp.status_code == 200

    rep = RunlogSession(store, mode="replay")
    with rep.case("http_req") as case:
        session = instrument_requests(_FakeRequestsSession(fail=True), case)
        replayed = session.get("https://api.example.test/items", params={"limit": 5})
        assert isinstance(replayed, ReplayedHTTPResponse)
        assert replayed.status_code == 200
        assert replayed.json() == {"ok": True, "method": "get"}
        replayed.raise_for_status()

    cassette = store.load("http_req")
    assert cassette.steps[0].type == "tool"
    assert cassette.steps[0].name == "http.GET"


def test_httpx_async_middleware_record_and_replay(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)

    async def run(mode: str, *, fail: bool) -> Any:
        session = RunlogSession(store, mode=mode)  # type: ignore[arg-type]
        with session.case("http_async") as case:
            client = instrument_httpx(_FakeAsyncHttpxClient(fail=fail), case)
            return await client.post("https://api.example.test/orders", json={"id": 42})

    asyncio.run(run("record", fail=False))
    replayed = asyncio.run(run("replay", fail=True))
    assert replayed.status_code == 201
    assert replayed.json() == {"created": True}


def test_replayed_http_response_raise_for_status() -> None:
    err = ReplayedHTTPResponse(status_code=502, text="bad gateway", url="https://example.test")
    with pytest.raises(RuntimeError, match="HTTP 502"):
        err.raise_for_status()
