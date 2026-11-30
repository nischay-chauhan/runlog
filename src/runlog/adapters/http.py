"""HTTP middleware adapters for ``httpx`` and ``requests``.

Record and replay outbound HTTP requests as Runlog tool steps so any API-backed
tool works deterministically offline without network access.
"""

from __future__ import annotations

import inspect
import json
from typing import Any

from runlog.recorder import Case

_HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


class ReplayedHTTPResponse:
    """Lightweight duck-typed HTTP response reconstructed during replay."""

    def __init__(
        self,
        *,
        status_code: int,
        headers: dict[str, str] | None = None,
        text: str = "",
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text
        self.content = text.encode("utf-8")
        self.url = url

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code} for {self.url}")


def _serialize_http_response(response: Any) -> dict[str, Any]:
    headers = getattr(response, "headers", {})
    return {
        "status_code": int(getattr(response, "status_code", 200)),
        "headers": dict(headers) if hasattr(headers, "items") else {},
        "text": str(getattr(response, "text", "")),
        "url": str(getattr(response, "url", "")),
    }


def _deserialize_http_response(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    return ReplayedHTTPResponse(
        status_code=int(data.get("status_code", 200)),
        headers={str(k): str(v) for k, v in dict(data.get("headers", {})).items()},
        text=str(data.get("text", "")),
        url=str(data.get("url", "")),
    )


def _http_request_payload(
    method: str, url: Any, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any]:
    payload: dict[str, Any] = {"method": method.upper(), "url": str(url)}
    if args:
        payload["args"] = args
    if kwargs:
        payload["kwargs"] = kwargs
    return payload


class InstrumentedRequests:
    """Recording proxy around a ``requests.Session`` or ``requests`` module."""

    def __init__(self, client: Any, case: Case, *, name_prefix: str = "http") -> None:
        self._client = client
        self._case = case
        self._name_prefix = name_prefix

    def request(self, method: str, url: Any, *args: Any, **kwargs: Any) -> Any:
        upper = method.upper()
        return self._case.tool(
            name=f"{self._name_prefix}.{upper}",
            args=_http_request_payload(upper, url, args, kwargs),
            call=lambda: self._client.request(method, url, *args, **kwargs),
            serialize=_serialize_http_response,
            deserialize=_deserialize_http_response,
        )

    def __getattr__(self, name: str) -> Any:
        lower = name.lower()
        if lower in _HTTP_METHODS:

            def _verb(url: Any, *args: Any, **kwargs: Any) -> Any:
                return self.request(lower, url, *args, **kwargs)

            return _verb
        return getattr(self._client, name)


class InstrumentedHttpx:
    """Recording proxy around an ``httpx.Client`` or ``httpx.AsyncClient``."""

    def __init__(self, client: Any, case: Case, *, name_prefix: str = "http") -> None:
        self._client = client
        self._case = case
        self._name_prefix = name_prefix

    def request(self, method: str, url: Any, *args: Any, **kwargs: Any) -> Any:
        upper = method.upper()
        payload = _http_request_payload(upper, url, args, kwargs)
        step_name = f"{self._name_prefix}.{upper}"
        if inspect.iscoroutinefunction(self._client.request):
            return self._request_async(step_name, payload, method, url, args, kwargs)
        return self._case.tool(
            name=step_name,
            args=payload,
            call=lambda: self._client.request(method, url, *args, **kwargs),
            serialize=_serialize_http_response,
            deserialize=_deserialize_http_response,
        )

    async def _request_async(
        self,
        step_name: str,
        payload: dict[str, Any],
        method: str,
        url: Any,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        return await self._case.tool_async(
            name=step_name,
            args=payload,
            call=lambda: self._client.request(method, url, *args, **kwargs),
            serialize=_serialize_http_response,
            deserialize=_deserialize_http_response,
        )

    def __getattr__(self, name: str) -> Any:
        lower = name.lower()
        if lower in _HTTP_METHODS:

            def _verb(url: Any, *args: Any, **kwargs: Any) -> Any:
                return self.request(lower, url, *args, **kwargs)

            return _verb
        return getattr(self._client, name)


def instrument_requests(
    client: Any, case: Case, *, name_prefix: str = "http"
) -> InstrumentedRequests:
    """Wrap ``requests`` or a ``requests.Session`` to record HTTP calls as tool steps."""

    return InstrumentedRequests(client, case, name_prefix=name_prefix)


def instrument_httpx(client: Any, case: Case, *, name_prefix: str = "http") -> InstrumentedHttpx:
    """Wrap an ``httpx.Client`` or ``httpx.AsyncClient`` to record HTTP calls as tool steps."""

    return InstrumentedHttpx(client, case, name_prefix=name_prefix)
