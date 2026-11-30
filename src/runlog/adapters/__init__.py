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

from runlog.adapters.anthropic import instrument_anthropic
from runlog.adapters.gemini import instrument_gemini
from runlog.adapters.http import instrument_httpx, instrument_requests
from runlog.adapters.langchain import instrument_chat_model
from runlog.adapters.litellm import instrument_litellm
from runlog.adapters.openai import instrument_openai
from runlog.adapters.openai_agents import instrument_agent, instrument_agents_runner

__all__ = [
    "instrument_agent",
    "instrument_agents_runner",
    "instrument_anthropic",
    "instrument_chat_model",
    "instrument_gemini",
    "instrument_httpx",
    "instrument_litellm",
    "instrument_openai",
    "instrument_requests",
]
