"""Custom tool instrumentation tests."""

from __future__ import annotations

import asyncio

from runlog import instrument_tool
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


def test_sync_tool_records_named_arguments(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("sync-tool") as case:

        @instrument_tool(case)
        def add(left: int, right: int) -> int:
            return left + right

        assert add(2, 3) == 5

    step = store.load("sync-tool").steps[0]
    assert step.type == "tool"
    assert step.name == "add"
    assert step.request == {"left": 2, "right": 3}
    assert step.response == 5

    replay = RunlogSession(store, mode="replay")
    with replay.case("sync-tool") as case:

        @instrument_tool(case)
        def add(left: int, right: int) -> int:
            raise AssertionError("the real tool was called during replay")

        assert add(2, 3) == 5


def test_tool_name_and_hooks(store: CassetteStore) -> None:
    class Result:
        def __init__(self, value: str) -> None:
            self.value = value

    session = RunlogSession(store, mode="record")
    with session.case("hooked") as case:

        @instrument_tool(
            case,
            name="lookup_customer",
            serialize=lambda result: {"value": result.value},
            deserialize=lambda data: Result(data["value"]),
        )
        def lookup(customer_id: str) -> Result:
            return Result(f"customer:{customer_id}")

        assert lookup("cust_42").value == "customer:cust_42"

    step = store.load("hooked").steps[0]
    assert step.name == "lookup_customer"
    assert step.request == {"customer_id": "cust_42"}
    assert step.response == {"value": "customer:cust_42"}

    replay = RunlogSession(store, mode="replay")
    with replay.case("hooked") as case:

        @instrument_tool(
            case,
            name="lookup_customer",
            deserialize=lambda data: Result(data["value"]),
        )
        def lookup(customer_id: str) -> Result:
            raise AssertionError("the real tool was called during replay")

        replayed = lookup("cust_42")

    assert isinstance(replayed, Result)
    assert replayed.value == "customer:cust_42"


def test_async_tool_record_and_replay(store: CassetteStore) -> None:
    async def record() -> str:
        session = RunlogSession(store, mode="record")
        with session.case("async-tool") as case:

            @instrument_tool(case, name="fetch_profile")
            async def fetch(user_id: int) -> str:
                return f"profile:{user_id}"

            return await fetch(7)

    assert asyncio.run(record()) == "profile:7"
    assert store.load("async-tool").steps[0].request == {"user_id": 7}

    async def replay() -> str:
        session = RunlogSession(store, mode="replay")
        with session.case("async-tool") as case:

            @instrument_tool(case, name="fetch_profile")
            async def fetch(user_id: int) -> str:
                raise AssertionError("the real tool was called during replay")

            return await fetch(7)

    assert asyncio.run(replay()) == "profile:7"


def test_fallback_when_signature_is_unavailable(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("fallback") as case:
        tool = instrument_tool(case, name="opaque")(int)
        assert tool("42") == 42

    assert store.load("fallback").steps[0].request == {"args": ["42"], "kwargs": {}}
