"""Instrument custom Python tools for record/replay.

Most agents call ordinary Python functions as tools. ``instrument_tool`` wraps
one of those functions so its arguments and result become a Runlog step:

    from runlog import instrument_tool

    def test_lookup(runlog):
        with runlog.case("lookup") as case:
            lookup = instrument_tool(case, name="lookup_customer")(lookup_customer)
            result = lookup("cust_42")

        runlog.assert_snapshot(result)

During replay the wrapped function is never called; the recorded result is
returned. Sync and async functions are both supported.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from runlog.recorder import Case

F = TypeVar("F", bound=Callable[..., Any])


def _arguments(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    """Return a reviewable mapping of the call's arguments."""

    try:
        bound = inspect.signature(fn).bind(*args, **kwargs)
    except (TypeError, ValueError):
        return {"args": list(args), "kwargs": kwargs}
    return dict(bound.arguments)


def instrument_tool(
    case: Case,
    *,
    name: str | None = None,
    serialize: Callable[[Any], Any] | None = None,
    deserialize: Callable[[Any], Any] | None = None,
) -> Callable[[F], F]:
    """Wrap a custom tool so calls are recorded and replayed.

    Args:
        case: The active Runlog case.
        name: Recorded tool name. Defaults to the function's ``__name__``.
        serialize: Convert a non-JSON-native result before storing it.
        deserialize: Rebuild the result object during replay.

    Returns:
        A decorator that preserves the wrapped function's signature metadata.
    """

    def decorate(fn: F) -> F:
        raw_name = name or getattr(fn, "__name__", None)
        tool_name = str(raw_name) if raw_name else "tool"

        if inspect.iscoroutinefunction(fn):

            @wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return await case.tool_async(
                    name=tool_name,
                    args=_arguments(fn, args, kwargs),
                    call=lambda: fn(*args, **kwargs),
                    serialize=serialize,
                    deserialize=deserialize,
                )

            return cast(F, async_wrapper)

        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return case.tool(
                name=tool_name,
                args=_arguments(fn, args, kwargs),
                call=lambda: fn(*args, **kwargs),
                serialize=serialize,
                deserialize=deserialize,
            )

        return cast(F, wrapper)

    return decorate


__all__ = ["instrument_tool"]
