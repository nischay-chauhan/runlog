"""LLM-judge scoring for semantic equivalence of cassette outputs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from runlog.cassette import jsonable
from runlog.errors import RunlogError

_SYSTEM_PROMPT = (
    "You are a semantic equivalence judge for AI agent outputs. "
    "Given a recorded output and a new output, score how semantically equivalent they are "
    "on a scale from 0.0 (completely different) to 1.0 (identical meaning). "
    "Consider factual content, not wording. "
    'Reply with valid JSON only: {"score": <float>, "reasoning": <string>}'
)


@dataclass(frozen=True, slots=True)
class JudgeResult:
    """Semantic equivalence score returned by the LLM judge."""

    score: float
    reasoning: str
    model: str
    recorded_output: Any
    new_output: Any
    equivalent: bool
    threshold: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "reasoning": self.reasoning,
            "model": self.model,
            "recorded_output": jsonable(self.recorded_output),
            "new_output": jsonable(self.new_output),
            "equivalent": self.equivalent,
            "threshold": self.threshold,
        }


def judge_outputs(
    recorded: Any,
    new_output: Any,
    *,
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
    threshold: float = 0.8,
    base_url: str | None = None,
) -> JudgeResult:
    """Call an LLM judge to score semantic equivalence of two outputs."""

    try:
        import openai
    except ImportError as exc:
        raise RunlogError("openai package required: pip install runlog-dev[openai]") from exc

    recorded_text = json.dumps(jsonable(recorded), ensure_ascii=False)
    new_text = json.dumps(jsonable(new_output), ensure_ascii=False)

    user_message = f"Recorded output:\n{recorded_text}\n\nNew output:\n{new_text}"

    client_kwargs: dict[str, Any] = {}
    if api_key is not None:
        client_kwargs["api_key"] = api_key
    if base_url is not None:
        client_kwargs["base_url"] = base_url

    client = openai.OpenAI(**client_kwargs)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    )

    raw = response.choices[0].message.content
    if not isinstance(raw, str):
        raise RunlogError(f"judge returned empty or non-text response: {raw!r}")
    try:
        parsed = json.loads(raw)
        raw_score = float(parsed["score"])
        reasoning = str(parsed["reasoning"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise RunlogError(f"judge returned invalid JSON response: {raw!r}") from exc

    score = max(0.0, min(1.0, raw_score))

    return JudgeResult(
        score=score,
        reasoning=reasoning,
        model=model,
        recorded_output=recorded,
        new_output=new_output,
        equivalent=score >= threshold,
        threshold=threshold,
    )
