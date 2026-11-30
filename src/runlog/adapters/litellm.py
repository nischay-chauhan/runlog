"""LiteLLM adapter.

Wrap the ``litellm`` module (or a compatible client) so ``completion`` and
``acompletion`` calls are recorded and replayed through a :class:`~runlog.recorder.Case`.
"""

from __future__ import annotations

from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _usage(response: Any) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return Usage()

    if isinstance(usage, dict):
        in_tok = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        out_tok = usage.get("completion_tokens") or usage.get("output_tokens") or 0
    else:
        in_tok = getattr(usage, "prompt_tokens", None)
        if in_tok is None:
            in_tok = getattr(usage, "input_tokens", 0)
        out_tok = getattr(usage, "completion_tokens", None)
        if out_tok is None:
            out_tok = getattr(usage, "output_tokens", 0)

    hidden = getattr(response, "_hidden_params", None)
    cost = 0.0
    if isinstance(hidden, dict) and isinstance(hidden.get("response_cost"), (int, float)):
        cost = float(hidden["response_cost"])

    return Usage(
        input_tokens=int(in_tok or 0),
        output_tokens=int(out_tok or 0),
        cost_usd=cost,
    )


def _request(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"kwargs": kwargs}
    if args:
        payload["args"] = args
    return payload


def _deserialize_response(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    try:
        from litellm.types.utils import ModelResponse
    except ImportError:
        return data
    try:
        return ModelResponse.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class InstrumentedLiteLLM:
    """A recording proxy around ``litellm``."""

    def __init__(self, target: Any, case: Case, *, name: str = "litellm.completion") -> None:
        self._target = target
        self._case = case
        self._name = name

    def completion(self, *args: Any, **kwargs: Any) -> Any:
        return self._case.llm(
            name=self._name,
            request=_request(args, kwargs),
            call=lambda: self._target.completion(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    async def acompletion(self, *args: Any, **kwargs: Any) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=_request(args, kwargs),
            call=lambda: self._target.acompletion(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target, name)


def instrument_litellm(
    target: Any, case: Case, *, name: str = "litellm.completion"
) -> InstrumentedLiteLLM:
    """Wrap ``litellm`` so ``completion`` and ``acompletion`` are recorded and replayed."""

    return InstrumentedLiteLLM(target, case, name=name)
