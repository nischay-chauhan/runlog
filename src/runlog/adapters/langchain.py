"""LangChain adapter.

Wrap a chat model so ``invoke`` and ``ainvoke`` are recorded and replayed::

    from langchain_openai import ChatOpenAI
    from runlog.adapters.langchain import instrument_chat_model

    model = instrument_chat_model(ChatOpenAI(model="gpt-4.1-mini"), case)
    response = model.invoke("Hello")

The proxy is duck-typed: ``langchain-core`` is imported lazily, only when replay
tries to rebuild a recorded ``AIMessage``. If it is not installed, replay
returns the stored JSON dictionary instead.
"""

from __future__ import annotations

from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _config_for_recording(config: Any) -> Any:
    """Return a deterministic, JSON-safe view of a RunnableConfig.

    Callback handlers are live objects that do not affect model behavior and
    often contain unstable reprs (memory addresses), so they are omitted from
    the request fingerprint.
    """

    if config is None:
        return None
    if not isinstance(config, dict):
        return config
    return {key: value for key, value in config.items() if key != "callbacks"}


def _request(inputs: Any, config: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Build the recorded request payload for a chat model invocation."""

    payload: dict[str, Any] = {"input": inputs}
    filtered_config = _config_for_recording(config)
    if filtered_config is not None:
        payload["config"] = filtered_config
    if kwargs:
        payload["kwargs"] = kwargs
    return payload


def _usage(message: Any) -> Usage:
    """Extract token usage from an AIMessage-like object."""

    usage = getattr(message, "usage_metadata", None)
    if isinstance(usage, dict):
        return Usage(
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
        )

    # Older providers expose token counts under response_metadata instead.
    metadata = getattr(message, "response_metadata", None)
    if isinstance(metadata, dict):
        token_usage = metadata.get("token_usage") or metadata.get("usage") or {}
        if isinstance(token_usage, dict):
            return Usage(
                input_tokens=int(
                    token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0
                ),
                output_tokens=int(
                    token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0
                ),
            )

    return Usage()


def _deserialize_message(data: Any) -> Any:
    """Rebuild an AIMessage when langchain-core is available."""

    if not isinstance(data, dict):
        return data
    try:
        from langchain_core.messages import AIMessage
    except ImportError:
        return data
    try:
        return AIMessage.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class InstrumentedChatModel:
    """A recording proxy around a LangChain chat model.

    ``invoke`` and ``ainvoke`` are instrumented. Everything else, including
    ``bind_tools`` and ``with_structured_output``, is delegated to the wrapped
    model. Wrap the result of those calls to keep recording::

        model = instrument_chat_model(raw_model.bind_tools(tools), case)
    """

    def __init__(self, model: Any, case: Case, *, name: str = "langchain.chat") -> None:
        self._model = model
        self._case = case
        self._name = name

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return self._case.llm(
            name=self._name,
            request=_request(input, config, kwargs),
            call=lambda: self._model.invoke(input, config=config, **kwargs),
            usage=_usage,
            deserialize=_deserialize_message,
        )

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=_request(input, config, kwargs),
            call=lambda: self._model.ainvoke(input, config=config, **kwargs),
            usage=_usage,
            deserialize=_deserialize_message,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._model, name)


def instrument_chat_model(
    model: Any, case: Case, *, name: str = "langchain.chat"
) -> InstrumentedChatModel:
    """Wrap a LangChain chat model so its calls are recorded and replayed.

    Args:
        model: A ``BaseChatModel`` instance.
        case: The active Runlog case.
        name: Recorded step name.

    Returns:
        A proxy with the same call shape as the wrapped model.
    """

    return InstrumentedChatModel(model, case, name=name)
