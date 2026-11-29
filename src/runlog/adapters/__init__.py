"""Adapters for LLM SDKs.

Adapters are intentionally thin: they translate an SDK call into
``Case.llm(...)`` or ``Case.tool(...)`` and pass a serializer for the SDK's
response object.

Planned adapters:

- ``openai`` — Chat Completions and Responses API
- ``langchain`` — chat models and tool calls
- ``anthropic`` — Messages API

See ``docs/roadmap.md``.
"""
