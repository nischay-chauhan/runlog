"""LangChain adapter tests using a fake chat model (no network)."""

from __future__ import annotations

import asyncio
from typing import Any

from runlog.adapters.langchain import instrument_chat_model
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _Message:
    def __init__(self, content: str) -> None:
        self.content = content
        self.usage_metadata = {
            "input_tokens": 7,
            "output_tokens": 3,
            "total_tokens": 10,
        }
        self.response_metadata = {"model": "fake"}

    def model_dump(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "additional_kwargs": {},
            "response_metadata": self.response_metadata,
            "type": "ai",
            "name": None,
            "id": None,
            "tool_calls": [],
            "invalid_tool_calls": [],
            "usage_metadata": self.usage_metadata,
        }


class _Model:
    def __init__(self, *, fail: bool = False, message: Any = None) -> None:
        self.fail = fail
        self.message = _Message("hello") if message is None else message
        self.calls: list[tuple[Any, Any, dict[str, Any]]] = []

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        if self.fail:
            raise AssertionError("the real chat model was called")
        self.calls.append((input, config, kwargs))
        return self.message


class _AsyncModel:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[Any, Any, dict[str, Any]]] = []

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> _Message:
        if self.fail:
            raise AssertionError("the real chat model was called")
        self.calls.append((input, config, kwargs))
        return _Message("hello")


class _LegacyMessage(_Message):
    """An older provider message with usage under response_metadata."""

    def __init__(self) -> None:
        super().__init__("hello")
        self.usage_metadata = None
        self.response_metadata = {
            "token_usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }


class _BareMessage:
    """A message with no usage metadata at all."""

    def __init__(self, payload: Any = None) -> None:
        self.content = "hello"
        self.usage_metadata = None
        self.response_metadata = None
        self.payload = payload if payload is not None else {"content": "hello"}

    def model_dump(self) -> Any:
        return self.payload


def _content(message: Any) -> Any:
    if isinstance(message, dict):
        return message["content"]
    return message.content


def test_chat_model_record_then_replay(store: CassetteStore) -> None:
    config = {"callbacks": [object()], "tags": ["test"]}
    session = RunlogSession(store, mode="record")
    with session.case("chat") as case:
        result = instrument_chat_model(_Model(), case).invoke("hi", config=config)
    assert result.content == "hello"

    step = store.load("chat").steps[0]
    assert step.type == "llm"
    assert step.name == "langchain.chat"
    assert step.request["input"] == "hi"
    assert step.request["config"] == {"tags": ["test"]}
    assert "callbacks" not in step.request["config"]
    assert step.usage.input_tokens == 7
    assert step.usage.output_tokens == 3

    replay = RunlogSession(store, mode="replay")
    with replay.case("chat") as case:
        replayed = instrument_chat_model(_Model(fail=True), case).invoke(
            "hi", config={"callbacks": [object()], "tags": ["test"]}
        )

    assert _content(replayed) == "hello"


def test_async_chat_model_record_then_replay(store: CassetteStore) -> None:
    async def record() -> _Message:
        session = RunlogSession(store, mode="record")
        with session.case("async-chat") as case:
            return await instrument_chat_model(_AsyncModel(), case).ainvoke("hi")

    result = asyncio.run(record())
    assert result.content == "hello"

    async def replay() -> Any:
        session = RunlogSession(store, mode="replay")
        with session.case("async-chat") as case:
            return await instrument_chat_model(_AsyncModel(fail=True), case).ainvoke("hi")

    assert _content(asyncio.run(replay())) == "hello"
    assert store.load("async-chat").steps[0].usage.input_tokens == 7


def test_config_is_omitted_when_not_provided(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("chat") as case:
        instrument_chat_model(_Model(), case).invoke("hi")

    assert "config" not in store.load("chat").steps[0].request


def test_non_mapping_config_and_kwargs_are_recorded(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("thread") as case:
        instrument_chat_model(_Model(), case).invoke("hi", config="thread-1", temperature=0.2)

    request = store.load("thread").steps[0].request
    assert request["config"] == "thread-1"
    assert request["kwargs"] == {"temperature": 0.2}


def test_usage_falls_back_to_response_metadata(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("legacy") as case:
        instrument_chat_model(_Model(message=_LegacyMessage()), case).invoke("hi")

    usage = store.load("legacy").steps[0].usage
    assert usage.input_tokens == 5
    assert usage.output_tokens == 2


def test_message_without_usage_records_zero_tokens(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("no-usage") as case:
        instrument_chat_model(_Model(message=_BareMessage()), case).invoke("hi")

    usage = store.load("no-usage").steps[0].usage
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0


def test_replay_returns_non_mapping_messages_unchanged(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("plain") as case:
        instrument_chat_model(_Model(message="plain text"), case).invoke("hi")

    replay = RunlogSession(store, mode="replay")
    with replay.case("plain") as case:
        replayed = instrument_chat_model(_Model(fail=True), case).invoke("hi")

    assert replayed == "plain text"


def test_untouched_model_attributes_are_delegated(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("delegation") as case:
        raw = _Model()
        raw.bind_tools = object()

        proxy = instrument_chat_model(raw, case)
        assert proxy.bind_tools is raw.bind_tools
