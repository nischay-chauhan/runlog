"""Adapters for LLM SDKs.

Adapters are thin, duck-typed proxies. They translate an SDK call into
``Case.llm(...)`` with a serializer and a deserializer, so record/replay logic
stays in :mod:`runlog.recorder`.

- :func:`runlog.adapters.openai.instrument_openai` — Chat Completions and
  Responses API, sync and async.
- :func:`runlog.adapters.langchain.instrument_chat_model` — chat models,
  ``invoke`` and ``ainvoke``.

The SDK packages are optional. They are imported lazily when replay rebuilds a
recorded response, so cassettes remain readable without the SDK installed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from runlog.adapters.anthropic import instrument_anthropic
from runlog.adapters.gemini import instrument_gemini
from runlog.adapters.http import instrument_httpx, instrument_requests
from runlog.adapters.langchain import instrument_chat_model
from runlog.adapters.litellm import instrument_litellm
from runlog.adapters.openai import instrument_openai
from runlog.adapters.openai_agents import instrument_agent, instrument_agents_runner
from runlog.errors import RunlogError
from runlog.tools import instrument_tool

if TYPE_CHECKING:
    from runlog.recorder import Case


def instrument(target: Any, case: Case, *, name: str | None = None) -> Any:
    """Wrap an LLM client, agent, HTTP client, or tool function automatically."""

    if hasattr(target, "messages") and hasattr(target.messages, "create"):
        return instrument_anthropic(target, case, name_prefix=name or "anthropic")
    if (hasattr(target, "chat") and hasattr(target.chat, "completions")) or hasattr(
        target, "responses"
    ):
        return instrument_openai(target, case, name_prefix=name or "openai")
    if hasattr(target, "models") and hasattr(target.models, "generate_content"):
        return instrument_gemini(target, case, name_prefix=name or "gemini")
    if hasattr(target, "completion") and hasattr(target, "acompletion"):
        return instrument_litellm(target, case, name=name or "litellm.completion")
    if hasattr(target, "invoke") and hasattr(target, "ainvoke"):
        return instrument_chat_model(target, case, name=name or "langchain.chat")
    if hasattr(target, "run") and hasattr(target, "run_sync"):
        return instrument_agents_runner(target, case, name_prefix=name or "openai_agents")
    if hasattr(target, "tools") and (hasattr(target, "handoffs") or hasattr(target, "model")):
        return instrument_agent(target, case, name_prefix=name or "openai_agents")
    if hasattr(target, "request") and callable(target.request):
        module_name = getattr(type(target), "__module__", "")
        if "httpx" in module_name:
            return instrument_httpx(target, case, name_prefix=name or "http")
        return instrument_requests(target, case, name_prefix=name or "http")
    if callable(target):
        return instrument_tool(case, name=name)(target)
    raise RunlogError(
        f"cannot auto-instrument {type(target).__name__!r}; "
        "use a specific instrument_* adapter or case.llm/case.tool"
    )


__all__ = [
    "instrument",
    "instrument_agent",
    "instrument_agents_runner",
    "instrument_anthropic",
    "instrument_chat_model",
    "instrument_gemini",
    "instrument_httpx",
    "instrument_litellm",
    "instrument_openai",
    "instrument_requests",
    "instrument_tool",
]
