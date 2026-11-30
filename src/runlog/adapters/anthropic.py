"""Anthropic Claude adapter.

Wrap an ``Anthropic`` or ``AsyncAnthropic`` client so ``messages.create``
calls are recorded and replayed through a :class:`~runlog.recorder.Case`.
"""

from __future__ import annotations

import inspect
from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _usage(response: Any) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage()
    if isinstance(usage, dict):
        return Usage(
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
        )
    return Usage(
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
    )


def _request(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"kwargs": kwargs}
    if args:
        payload["args"] = args
    return payload


def _deserialize_message(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    try:
        from anthropic.types import Message
    except ImportError:
        return data
    try:
        return Message.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class _MessagesProxy:
    """Intercept ``client.messages.create``."""

    def __init__(self, messages: Any, case: Case, name: str) -> None:
        self._messages = messages
        self._case = case
        self._name = name

    def create(self, *args: Any, **kwargs: Any) -> Any:
        request = _request(args, kwargs)
        if inspect.iscoroutinefunction(self._messages.create):
            return self._create_async(request, args, kwargs)
        return self._case.llm(
            name=self._name,
            request=request,
            call=lambda: self._messages.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_message,
        )

    async def _create_async(
        self, request: dict[str, Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=request,
            call=lambda: self._messages.create(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_message,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._messages, name)


class InstrumentedAnthropic:
    """A recording proxy around an Anthropic client."""

    def __init__(self, client: Any, case: Case, *, name_prefix: str = "anthropic") -> None:
        self._client = client
        self._case = case
        self._name_prefix = name_prefix

    @property
    def messages(self) -> _MessagesProxy:
        return _MessagesProxy(
            self._client.messages,
            self._case,
            f"{self._name_prefix}.messages",
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def instrument_anthropic(
    client: Any, case: Case, *, name_prefix: str = "anthropic"
) -> InstrumentedAnthropic:
    """Wrap an ``Anthropic`` or ``AsyncAnthropic`` client for record/replay."""

    return InstrumentedAnthropic(client, case, name_prefix=name_prefix)
