"""OpenAI adapter tests using fake clients (no network)."""

from __future__ import annotations

import asyncio
from typing import Any

from runlog.adapters.openai import instrument_openai
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


class _ChatUsage:
    prompt_tokens = 12
    completion_tokens = 4


class _ChatCompletion:
    def __init__(self, content: str) -> None:
        self.content = content
        self.usage = _ChatUsage()

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-test",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": self.content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": 4,
                "total_tokens": 16,
            },
        }


class _Completions:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _ChatCompletion:
        if self.fail:
            raise AssertionError("the real OpenAI client was called")
        self.calls.append(kwargs)
        return _ChatCompletion("hello")


class _Chat:
    def __init__(self, *, fail: bool = False) -> None:
        self.completions = _Completions(fail=fail)


class _ResponseUsage:
    input_tokens = 3
    output_tokens = 2


class _Response:
    def __init__(self) -> None:
        self.output_text = "hello"
        self.usage = _ResponseUsage()

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": "resp-test",
            "object": "response",
            "created_at": 0,
            "status": "completed",
            "model": "gpt-test",
            "output": [],
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "usage": {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5},
        }


class _Responses:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _Response:
        if self.fail:
            raise AssertionError("the real OpenAI client was called")
        self.calls.append(kwargs)
        return _Response()


class _Client:
    def __init__(self, *, fail: bool = False) -> None:
        self.chat = _Chat(fail=fail)
        self.responses = _Responses(fail=fail)


class _AsyncCompletions:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> _ChatCompletion:
        if self.fail:
            raise AssertionError("the real OpenAI client was called")
        self.calls.append(kwargs)
        return _ChatCompletion("hello")


class _AsyncChat:
    def __init__(self, *, fail: bool = False) -> None:
        self.completions = _AsyncCompletions(fail=fail)


class _AsyncClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.chat = _AsyncChat(fail=fail)


class _StaticCompletions:
    def __init__(self, response: Any) -> None:
        self._response = response

    def create(self, *args: Any, **kwargs: Any) -> Any:
        return self._response


class _StaticChat:
    def __init__(self, response: Any) -> None:
        self.completions = _StaticCompletions(response)


class _ChatClient:
    def __init__(self, response: Any) -> None:
        self.chat = _StaticChat(response)


class _StaticResponses:
    def __init__(self, response: Any) -> None:
        self._response = response

    def create(self, *args: Any, **kwargs: Any) -> Any:
        return self._response


class _ResponsesClient:
    def __init__(self, response: Any) -> None:
        self.responses = _StaticResponses(response)


class _AsyncResponses:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def create(self, **kwargs: Any) -> _Response:
        if self.fail:
            raise AssertionError("the real OpenAI client was called")
        return _Response()


class _AsyncResponsesClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.responses = _AsyncResponses(fail=fail)


class _BareResponse:
    """A response-like object with a caller-supplied JSON dump."""

    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.usage = None

    def model_dump(self) -> Any:
        return self.payload


def _chat_content(response: Any) -> Any:
    if isinstance(response, dict):
        return response["choices"][0]["message"]["content"]
    return response.choices[0].message.content


def _response_id(response: Any) -> Any:
    if isinstance(response, dict):
        return response["id"]
    return response.id


def test_chat_completion_record_then_replay(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("chat") as case:
        result = instrument_openai(_Client(), case).chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )
    assert result.content == "hello"

    step = store.load("chat").steps[0]
    assert step.type == "llm"
    assert step.name == "openai.chat.completions"
    assert step.request["kwargs"]["model"] == "gpt-test"
    assert step.usage.input_tokens == 12
    assert step.usage.output_tokens == 4

    replay = RunlogSession(store, mode="replay")
    with replay.case("chat") as case:
        replayed = instrument_openai(_Client(fail=True), case).chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )

    assert _chat_content(replayed) == "hello"


def test_responses_record_then_replay(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("response") as case:
        result = instrument_openai(_Client(), case).responses.create(
            model="gpt-test",
            input="hi",
        )
    assert result.output_text == "hello"

    step = store.load("response").steps[0]
    assert step.name == "openai.responses"
    assert step.usage.input_tokens == 3
    assert step.usage.output_tokens == 2

    replay = RunlogSession(store, mode="replay")
    with replay.case("response") as case:
        replayed = instrument_openai(_Client(fail=True), case).responses.create(
            model="gpt-test",
            input="hi",
        )

    assert _response_id(replayed) == "resp-test"


def test_async_chat_completion_record_then_replay(store: CassetteStore) -> None:
    async def record() -> _ChatCompletion:
        session = RunlogSession(store, mode="record")
        with session.case("async-chat") as case:
            return await instrument_openai(_AsyncClient(), case).chat.completions.create(
                model="gpt-test",
                messages=[{"role": "user", "content": "hi"}],
            )

    result = asyncio.run(record())
    assert result.content == "hello"

    async def replay() -> Any:
        session = RunlogSession(store, mode="replay")
        with session.case("async-chat") as case:
            return await instrument_openai(_AsyncClient(fail=True), case).chat.completions.create(
                model="gpt-test",
                messages=[{"role": "user", "content": "hi"}],
            )

    assert _chat_content(asyncio.run(replay())) == "hello"
    assert store.load("async-chat").steps[0].usage.input_tokens == 12


def test_name_prefix_controls_recorded_step_names(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("named") as case:
        instrument_openai(_Client(), case, name_prefix="support").chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )

    assert store.load("named").steps[0].name == "support.chat.completions"


def test_async_responses_record_then_replay(store: CassetteStore) -> None:
    async def record() -> _Response:
        session = RunlogSession(store, mode="record")
        with session.case("async-response") as case:
            return await instrument_openai(_AsyncResponsesClient(), case).responses.create(
                model="gpt-test",
                input="hi",
            )

    result = asyncio.run(record())
    assert result.output_text == "hello"

    async def replay() -> Any:
        session = RunlogSession(store, mode="replay")
        with session.case("async-response") as case:
            return await instrument_openai(_AsyncResponsesClient(fail=True), case).responses.create(
                model="gpt-test", input="hi"
            )

    assert _response_id(asyncio.run(replay())) == "resp-test"
    assert store.load("async-response").steps[0].usage.output_tokens == 2


def test_positional_arguments_are_recorded(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("positional") as case:
        instrument_openai(_ChatClient(_ChatCompletion("hello")), case).chat.completions.create(
            "gpt-test",
            messages=[{"role": "user", "content": "hi"}],
        )

    step = store.load("positional").steps[0]
    assert step.request["args"] == ["gpt-test"]
    assert step.request["kwargs"]["messages"] == [{"role": "user", "content": "hi"}]


def test_response_without_usage_records_zero_tokens(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("no-usage") as case:
        instrument_openai(_ChatClient(_BareResponse({"id": "bare"})), case).chat.completions.create(
            model="gpt-test",
        )

    usage = store.load("no-usage").steps[0].usage
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0


def test_replay_keeps_unknown_responses_as_json(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("unknown") as case:
        instrument_openai(
            _ChatClient(_BareResponse({"id": "unknown"})), case
        ).chat.completions.create(
            model="gpt-test",
        )

    replay = RunlogSession(store, mode="replay")
    with replay.case("unknown") as case:
        replayed = instrument_openai(_Client(fail=True), case).chat.completions.create(
            model="gpt-test",
        )

    assert replayed == {"id": "unknown"}


def test_replay_returns_non_mapping_responses_unchanged(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("plain") as case:
        instrument_openai(_ChatClient("plain text"), case).chat.completions.create(
            model="gpt-test",
        )

    replay = RunlogSession(store, mode="replay")
    with replay.case("plain") as case:
        replayed = instrument_openai(_Client(fail=True), case).chat.completions.create(
            model="gpt-test",
        )

    assert replayed == "plain text"


def test_untouched_client_attributes_are_delegated(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("delegation") as case:
        raw = _Client()
        raw.models = object()
        raw.chat.extra = object()
        raw.chat.completions.extra = object()
        raw.responses.extra = object()

        proxy = instrument_openai(raw, case)
        assert proxy.models is raw.models
        assert proxy.chat.extra is raw.chat.extra
        assert proxy.chat.completions.extra is raw.chat.completions.extra
        assert proxy.responses.extra is raw.responses.extra
