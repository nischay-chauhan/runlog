"""OpenAI adapter.

Wrap an ``OpenAI`` or ``AsyncOpenAI`` client so Chat Completions and Responses
API calls are recorded and replayed through a :class:`~runlog.recorder.Case`::

    from openai import OpenAI
    from runlog.adapters.openai import instrument_openai

    client = instrument_openai(OpenAI(), case)
    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": "Hello"}],
    )

The proxy is duck-typed: the ``openai`` package is imported lazily, only when
replay tries to rebuild a recorded response. If it is not installed, replay
returns the stored JSON dictionary instead.
"""

from __future__ import annotations

import inspect
from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _usage(response: Any) -> Usage:
    """Extract token usage from a ChatCompletion or Response object."""

    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage()

    # Chat Completions uses prompt/completion tokens; the Responses API uses
    # input/output tokens. Support both without importing either SDK.
    input_tokens = getattr(usage, "input_tokens", None)
    if input_tokens is None:
        input_tokens = getattr(usage, "prompt_tokens", 0)
    output_tokens = getattr(usage, "output_tokens", None)
    if output_tokens is None:
        output_tokens = getattr(usage, "completion_tokens", 0)

    return Usage(
        input_tokens=int(input_tokens or 0),
        output_tokens=int(output_tokens or 0),
    )


def _request(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Build the recorded request payload for an SDK call."""

    payload: dict[str, Any] = {"kwargs": kwargs}
    if args:
        payload["args"] = args
    return payload


def _deserialize_chat(data: Any) -> Any:
    """Rebuild a ChatCompletion when the OpenAI SDK is available."""

    if not isinstance(data, dict):
        return data
    try:
        from openai.types.chat import ChatCompletion
    except ImportError:
        return data
    try:
        return ChatCompletion.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        # A cassette recorded with a different SDK version should still be
        # readable as plain JSON rather than crashing the test.
        return data


def _deserialize_response(data: Any) -> Any:
    """Rebuild a Responses API ``Response`` when the SDK is available."""

    if not isinstance(data, dict):
        return data
    try:
        from openai.types.responses import Response
    except ImportError:
        return data
    try:
        return Response.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class _CompletionsProxy:
    """Intercept ``client.chat.completions.create``."""

    def __init__(self, completions: Any, case: Case, name: str) -> None:
        self._completions = completions
        self._case = case
        self._name = name

    def create(self, *args: Any, **kwargs: Any) -> Any:
        request = _request(args, kwargs)
        if inspect.iscoroutinefunction(self._completions.create):
            return self._create_async(request, args, kwargs)
        return self._case.llm(
            name=self._name,
            request=request,
            call=lambda: self._completions.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_chat,
        )

    async def _create_async(
        self, request: dict[str, Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=request,
            call=lambda: self._completions.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_chat,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._completions, name)


class _ChatProxy:
    """Intercept the ``client.chat`` namespace."""

    def __init__(self, chat: Any, case: Case, name: str) -> None:
        self._chat = chat
        self._case = case
        self._name = name

    @property
    def completions(self) -> _CompletionsProxy:
        return _CompletionsProxy(self._chat.completions, self._case, self._name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._chat, name)


class _ResponsesProxy:
    """Intercept ``client.responses.create``."""

    def __init__(self, responses: Any, case: Case, name: str) -> None:
        self._responses = responses
        self._case = case
        self._name = name

    def create(self, *args: Any, **kwargs: Any) -> Any:
        request = _request(args, kwargs)
        if inspect.iscoroutinefunction(self._responses.create):
            return self._create_async(request, args, kwargs)
        return self._case.llm(
            name=self._name,
            request=request,
            call=lambda: self._responses.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    async def _create_async(
        self, request: dict[str, Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=request,
            call=lambda: self._responses.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._responses, name)


class InstrumentedOpenAI:
    """A recording proxy around an OpenAI client.

    Everything except ``chat.completions.create`` and ``responses.create`` is
    delegated to the wrapped client, so models, embeddings, files, and other
    namespaces keep working normally.
    """

    def __init__(self, client: Any, case: Case, *, name_prefix: str = "openai") -> None:
        self._client = client
        self._case = case
        self._name_prefix = name_prefix

    @property
    def chat(self) -> _ChatProxy:
        return _ChatProxy(
            self._client.chat,
            self._case,
            f"{self._name_prefix}.chat.completions",
        )

    @property
    def responses(self) -> _ResponsesProxy:
        return _ResponsesProxy(
            self._client.responses,
            self._case,
            f"{self._name_prefix}.responses",
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def instrument_openai(
    client: Any, case: Case, *, name_prefix: str = "openai"
) -> InstrumentedOpenAI:
    """Wrap an OpenAI client so its calls are recorded and replayed.

    Args:
        client: An ``OpenAI`` or ``AsyncOpenAI`` instance.
        case: The active Runlog case.
        name_prefix: Prefix for recorded step names.

    Returns:
        A proxy with the same call shape as the wrapped client.
    """

    return InstrumentedOpenAI(client, case, name_prefix=name_prefix)
