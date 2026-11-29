"""A deterministic fake SQL agent used to demonstrate Runlog.

It has no SDK dependencies: the "LLM" and "database" are lambdas. That makes
the record/replay loop easy to inspect, and means the example runs offline.
"""

from __future__ import annotations

from typing import Any

from runlog.recorder import Case

REIMBURSEMENTS = {"2026-10": 1200.00, "2026-11": 980.50}


def answer(question: str, case: Case) -> dict[str, Any]:
    """Plan a SQL query, run it, and summarize the result."""

    plan = case.llm(
        name="planner",
        request={
            "question": question,
            "schema": "reimbursements(month TEXT, amount REAL)",
        },
        call=lambda: {
            "sql": ("SELECT SUM(amount) AS total FROM reimbursements WHERE month = '2026-11'")
        },
    )

    rows = case.tool(
        name="run_sql",
        args={"query": plan["sql"]},
        call=lambda: [{"total": REIMBURSEMENTS["2026-11"]}],
    )

    return case.llm(
        name="responder",
        request={"question": question, "rows": rows},
        call=lambda: {"answer": "You refunded $980.50 in November 2026."},
    )
