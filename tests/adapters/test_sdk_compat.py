"""Compatibility tests against the real OpenAI and LangChain types.

These are skipped unless the optional extras are installed. CI runs them in a
dedicated job with ``uv sync --extra openai --extra langchain``.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("openai")
pytest.importorskip("langchain_core")

from langchain_core.messages import AIMessage
from openai.types.chat import ChatCompletion

from runlog.adapters.langchain import instrument_chat_model
from runlog.adapters.openai import instrument_openai
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore

CHAT_COMPLETION = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "created": 0,
    "model": "gpt-test",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hello"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11},
}


class _Completions:
    def __init__(self, response: ChatCompletion) -> None:
        self._response = response

    def create(self, **kwargs: Any) -> ChatCompletion:
        return self._response


class _Chat:
    def __init__(self, response: ChatCompletion) -> None:
        self.completions = _Completions(response)


class _OpenAIClient:
    def __init__(self, response: ChatCompletion) -> None:
        self.chat = _Chat(response)


class _LangChainModel:
    def __init__(self, message: AIMessage) -> None:
        self._message = message

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> AIMessage:
        return self._message

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> AIMessage:
        return self._message


def test_chat_completion_is_rebuilt_as_an_sdk_object(store: CassetteStore) -> None:
    response = ChatCompletion.model_validate(CHAT_COMPLETION)
    session = RunlogSession(store, mode="record")
    with session.case("sdk-chat") as case:
        recorded = instrument_openai(_OpenAIClient(response), case).chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )
    assert recorded.choices[0].message.content == "hello"

    replay = RunlogSession(store, mode="replay")
    with replay.case("sdk-chat") as case:
        replayed = instrument_openai(_OpenAIClient(response), case).chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )

    assert isinstance(replayed, ChatCompletion)
    assert replayed.choices[0].message.content == "hello"


def test_ai_message_is_rebuilt_as_a_langchain_object(store: CassetteStore) -> None:
    message = AIMessage(
        content="hello",
        usage_metadata={"input_tokens": 5, "output_tokens": 2, "total_tokens": 7},
    )
    session = RunlogSession(store, mode="record")
    with session.case("sdk-langchain") as case:
        recorded = instrument_chat_model(_LangChainModel(message), case).invoke("hi")
    assert recorded.content == "hello"

    replay = RunlogSession(store, mode="replay")
    with replay.case("sdk-langchain") as case:
        replayed = instrument_chat_model(_LangChainModel(message), case).invoke("hi")

    assert isinstance(replayed, AIMessage)
    assert replayed.content == "hello"
    assert replayed.usage_metadata is not None
    assert replayed.usage_metadata["input_tokens"] == 5
