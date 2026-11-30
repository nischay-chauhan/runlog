"""Google Gemini (``google-genai``) adapter.

Wrap a ``google.genai.Client`` so ``client.models.generate_content`` and
``client.aio.models.generate_content`` are recorded and replayed.
"""

from __future__ import annotations

import inspect
from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _usage(response: Any) -> Usage:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return Usage()
    if isinstance(meta, dict):
        in_tok = meta.get("prompt_token_count") or meta.get("input_tokens") or 0
        out_tok = meta.get("candidates_token_count") or meta.get("output_tokens") or 0
        return Usage(input_tokens=int(in_tok), output_tokens=int(out_tok))
    in_tok = getattr(meta, "prompt_token_count", None)
    if in_tok is None:
        in_tok = getattr(meta, "input_tokens", 0)
    out_tok = getattr(meta, "candidates_token_count", None)
    if out_tok is None:
        out_tok = getattr(meta, "output_tokens", 0)
    return Usage(input_tokens=int(in_tok or 0), output_tokens=int(out_tok or 0))


def _request(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"kwargs": kwargs}
    if args:
        payload["args"] = args
    return payload


def _deserialize_response(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    try:
        from google.genai.types import GenerateContentResponse
    except ImportError:
        return data
    try:
        return GenerateContentResponse.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class _ModelsProxy:
    """Intercept ``client.models.generate_content`` and ``client.aio.models.generate_content``."""

    def __init__(self, models: Any, case: Case, name: str) -> None:
        self._models = models
        self._case = case
        self._name = name

    def generate_content(self, *args: Any, **kwargs: Any) -> Any:
        request = _request(args, kwargs)
        if inspect.iscoroutinefunction(self._models.generate_content):
            return self._generate_content_async(request, args, kwargs)
        return self._case.llm(
            name=self._name,
            request=request,
            call=lambda: self._models.generate_content(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    async def _generate_content_async(
        self, request: dict[str, Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        return await self._case.llm_async(
            name=self._name,
            request=request,
            call=lambda: self._models.generate_content(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_response,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._models, name)


class _AsyncNamespaceProxy:
    """Intercept ``client.aio.models``."""

    def __init__(self, aio: Any, case: Case, name: str) -> None:
        self._aio = aio
        self._case = case
        self._name = name

    @property
    def models(self) -> _ModelsProxy:
        return _ModelsProxy(self._aio.models, self._case, self._name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._aio, name)


class InstrumentedGemini:
    """A recording proxy around a ``google.genai.Client``."""

    def __init__(self, client: Any, case: Case, *, name_prefix: str = "gemini") -> None:
        self._client = client
        self._case = case
        self._name_prefix = name_prefix

    @property
    def models(self) -> _ModelsProxy:
        return _ModelsProxy(
            self._client.models,
            self._case,
            f"{self._name_prefix}.models.generate_content",
        )

    @property
    def aio(self) -> _AsyncNamespaceProxy:
        return _AsyncNamespaceProxy(
            self._client.aio,
            self._case,
            f"{self._name_prefix}.models.generate_content",
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def instrument_gemini(
    client: Any, case: Case, *, name_prefix: str = "gemini"
) -> InstrumentedGemini:
    """Wrap a ``google.genai.Client`` for record/replay."""

    return InstrumentedGemini(client, case, name_prefix=name_prefix)
