"""OpenAI Agents SDK (``agents``) adapter.

Instrument an ``Agent`` or ``Runner`` so ``Runner.run()`` and
``Runner.run_sync()`` multi-step tool calls and model responses are captured
through a :class:`~runlog.recorder.Case`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from runlog.cassette import Usage
from runlog.recorder import Case


def _usage(response: Any) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage()
    if isinstance(usage, dict):
        in_tok = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
        out_tok = usage.get("output_tokens") or usage.get("completion_tokens") or 0
        return Usage(input_tokens=int(in_tok), output_tokens=int(out_tok))
    in_tok = getattr(usage, "input_tokens", None)
    if in_tok is None:
        in_tok = getattr(usage, "prompt_tokens", 0)
    out_tok = getattr(usage, "output_tokens", None)
    if out_tok is None:
        out_tok = getattr(usage, "completion_tokens", 0)
    return Usage(input_tokens=int(in_tok or 0), output_tokens=int(out_tok or 0))


def _deserialize_model_response(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    try:
        from agents.items import ModelResponse
    except ImportError:
        return data
    try:
        return ModelResponse.model_validate(data)
    except Exception:  # pragma: no cover - SDK schema drift
        return data


class _ModelProxy:
    """Wrap an Agents SDK ``Model`` object to record ``get_response`` calls."""

    def __init__(self, model: Any, case: Case, name: str) -> None:
        self._model = model
        self._case = case
        self._name = name

    async def get_response(self, *args: Any, **kwargs: Any) -> Any:
        payload: dict[str, Any] = {"kwargs": kwargs}
        if args:
            payload["args"] = args
        return await self._case.llm_async(
            name=self._name,
            request=payload,
            call=lambda: self._model.get_response(*args, **kwargs),
            usage=_usage,
            deserialize=_deserialize_model_response,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._model, name)


def _wrap_tool(tool: Any, case: Case, *, name_prefix: str) -> Any:
    on_invoke = getattr(tool, "on_invoke_tool", None)
    if not callable(on_invoke) or getattr(tool, "_runlog_wrapped", False):
        return tool
    tool_name = str(getattr(tool, "name", "tool"))
    step_name = f"{name_prefix}.tool.{tool_name}"

    async def wrapped_invoke(ctx: Any, input_json: str, *args: Any, **kwargs: Any) -> Any:
        req: dict[str, Any] = {"tool": tool_name, "input": input_json}
        if args:
            req["args"] = args
        if kwargs:
            req["kwargs"] = kwargs
        return await case.tool_async(
            name=step_name,
            args=req,
            call=lambda: on_invoke(ctx, input_json, *args, **kwargs),
        )

    tool.on_invoke_tool = wrapped_invoke
    tool._runlog_wrapped = True
    return tool


def instrument_agent(
    agent: Any,
    case: Case,
    *,
    name_prefix: str = "openai_agents",
    _seen: set[int] | None = None,
) -> Any:
    """Instrument an ``agents.Agent`` (its model, tools, and handoffs) in place."""

    seen = _seen if _seen is not None else set()
    agent_id = id(agent)
    if agent_id in seen:
        return agent
    seen.add(agent_id)

    model = getattr(agent, "model", None)
    if (
        model is not None
        and not isinstance(model, _ModelProxy)
        and callable(getattr(model, "get_response", None))
    ):
        agent.model = _ModelProxy(model, case, f"{name_prefix}.model")

    tools = getattr(agent, "tools", None)
    if isinstance(tools, list):
        for tool in tools:
            _wrap_tool(tool, case, name_prefix=name_prefix)

    handoffs = getattr(agent, "handoffs", None)
    if isinstance(handoffs, list):
        for target in handoffs:
            sub_agent = getattr(target, "agent", target)
            if sub_agent is not None:
                instrument_agent(sub_agent, case, name_prefix=name_prefix, _seen=seen)

    return agent


class InstrumentedRunner:
    """Proxy around ``agents.Runner`` that instruments agents before execution."""

    def __init__(self, runner: Any, case: Case, *, name_prefix: str = "openai_agents") -> None:
        self._runner = runner
        self._case = case
        self._name_prefix = name_prefix

    async def run(self, starting_agent: Any, input: Any, *args: Any, **kwargs: Any) -> Any:
        instrument_agent(starting_agent, self._case, name_prefix=self._name_prefix)
        if self._case.cassette.input is None:
            self._case.set_input(input)
        return await self._runner.run(starting_agent, input, *args, **kwargs)

    def run_sync(self, starting_agent: Any, input: Any, *args: Any, **kwargs: Any) -> Any:
        instrument_agent(starting_agent, self._case, name_prefix=self._name_prefix)
        if self._case.cassette.input is None:
            self._case.set_input(input)
        run_sync_fn: Callable[..., Any] = self._runner.run_sync
        return run_sync_fn(starting_agent, input, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runner, name)


def instrument_agents_runner(
    runner: Any, case: Case, *, name_prefix: str = "openai_agents"
) -> InstrumentedRunner:
    """Wrap ``agents.Runner`` so ``run`` and ``run_sync`` auto-instrument the agent."""

    return InstrumentedRunner(runner, case, name_prefix=name_prefix)
