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

from runlog.adapters.langchain import instrument_chat_model
from runlog.adapters.openai import instrument_openai

__all__ = ["instrument_chat_model", "instrument_openai"]
