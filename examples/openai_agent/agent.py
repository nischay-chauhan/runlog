"""An offline demo agent instrumented with the OpenAI adapter.

The ``DemoOpenAI`` client implements the same ``chat.completions.create`` shape
as ``openai.OpenAI`` but returns deterministic ``ChatCompletion`` objects, so
the demo needs no API key and no network. The adapter records the real SDK
types and rebuilds them on replay.

Swap ``DemoOpenAI()`` for ``OpenAI()`` in the test to run against the live API.
"""

from __future__ import annotations

import json
from typing import Any

from openai.types.chat import ChatCompletion

from runlog.adapters.openai import instrument_openai
from runlog.recorder import Case

MODEL = "gpt-4.1-mini"

PLANNER_PROMPT = (
    "You translate questions into SQL. "
    "Schema: reimbursements(month TEXT, amount REAL). "
    'Reply with JSON only: {"sql": "..."}'
)
ANSWER_PROMPT = "Answer the user's question using only the SQL result."

REIMBURSEMENTS = {"2026-10": 1200.00, "2026-11": 980.50}


def _completion(
    *,
    completion_id: str,
    content: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> ChatCompletion:
    """Build a real ChatCompletion without calling the API."""

    return ChatCompletion.model_validate(
        {
            "id": completion_id,
            "object": "chat.completion",
            "created": 0,
            "model": MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }
    )


class DemoCompletions:
    """Deterministic stand-in for ``client.chat.completions``."""

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> ChatCompletion:
        system = messages[0]["content"]
        if system == PLANNER_PROMPT:
            content = json.dumps(
                {"sql": ("SELECT SUM(amount) AS total FROM reimbursements WHERE month = '2026-11'")}
            )
            return _completion(
                completion_id="chatcmpl-plan",
                content=content,
                prompt_tokens=128,
                completion_tokens=24,
            )

        content = "You refunded $980.50 in November 2026."
        return _completion(
            completion_id="chatcmpl-answer",
            content=content,
            prompt_tokens=96,
            completion_tokens=12,
        )


class DemoChat:
    def __init__(self) -> None:
        self.completions = DemoCompletions()


class DemoOpenAI:
    """A tiny client with the same shape as ``openai.OpenAI``."""

    def __init__(self) -> None:
        self.chat = DemoChat()


def query_database(sql: str) -> list[dict[str, Any]]:
    """Run the one query this demo understands against an in-memory table."""

    if "SUM(amount)" not in sql or "2026-11" not in sql:
        raise ValueError("the demo only supports the November refund query")
    return [{"total": REIMBURSEMENTS["2026-11"]}]


def answer(question: str, case: Case, client: Any) -> str:
    """Plan a query, run it, and summarize the result.

    ``client`` is any object with an OpenAI-shaped ``chat.completions.create``;
    the adapter intercepts its calls, so the same code works with ``OpenAI()``.
    """

    client = instrument_openai(client, case, name_prefix="demo")

    plan_completion = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": PLANNER_PROMPT},
            {"role": "user", "content": question},
        ],
    )
    plan = json.loads(plan_completion.choices[0].message.content or "{}")

    rows = case.tool(
        name="run_sql",
        args={"query": plan["sql"]},
        call=lambda: query_database(plan["sql"]),
    )

    answer_completion = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": ANSWER_PROMPT},
            {
                "role": "user",
                "content": f"Question: {question}\nRows: {json.dumps(rows)}",
            },
        ],
    )
    return answer_completion.choices[0].message.content or ""
