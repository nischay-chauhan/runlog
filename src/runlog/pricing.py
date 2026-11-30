"""Offline model pricing and token-cost estimation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from runlog.cassette import Usage


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """USD price per 1M input and output tokens."""

    input_per_1m: float
    output_per_1m: float


# Approximate published list prices (USD per 1M tokens) used only when an SDK
# or caller does not supply an explicit cost_usd. Users can override or extend
# these via [tool.runlog.pricing] in pyproject.toml.
DEFAULT_PRICING: dict[str, ModelPricing] = {
    "gpt-5": ModelPricing(1.25, 10.00),
    "gpt-5-mini": ModelPricing(0.25, 2.00),
    "gpt-5-nano": ModelPricing(0.05, 0.40),
    "gpt-4.1": ModelPricing(2.00, 8.00),
    "gpt-4.1-mini": ModelPricing(0.40, 1.60),
    "gpt-4.1-nano": ModelPricing(0.10, 0.40),
    "gpt-4o": ModelPricing(2.50, 10.00),
    "gpt-4o-mini": ModelPricing(0.15, 0.60),
    "o3": ModelPricing(2.00, 8.00),
    "o3-mini": ModelPricing(1.10, 4.40),
    "o4-mini": ModelPricing(1.10, 4.40),
    "claude-opus-4": ModelPricing(15.00, 75.00),
    "claude-sonnet-4": ModelPricing(3.00, 15.00),
    "claude-3-7-sonnet": ModelPricing(3.00, 15.00),
    "claude-3-5-sonnet": ModelPricing(3.00, 15.00),
    "claude-3-5-haiku": ModelPricing(0.80, 4.00),
    "gemini-2.5-pro": ModelPricing(1.25, 10.00),
    "gemini-2.5-flash": ModelPricing(0.30, 2.50),
    "gemini-2.0-flash": ModelPricing(0.10, 0.40),
}


def extract_model_name(request: Any, response: Any = None) -> str | None:
    """Extract a model identifier from recorded request or response payloads."""

    if isinstance(response, Mapping):
        if isinstance(model := response.get("model"), str) and model:
            return model
        if isinstance(meta := response.get("response_metadata"), Mapping):
            for key in ("model_name", "model"):
                if isinstance(model := meta.get(key), str) and model:
                    return model

    if isinstance(request, Mapping):
        if isinstance(model := request.get("model"), str) and model:
            return model
        if (
            isinstance(kwargs := request.get("kwargs"), Mapping)
            and isinstance(model := kwargs.get("model"), str)
            and model
        ):
            return model
        if isinstance(config := request.get("config"), Mapping):
            configurable = config.get("configurable")
            if isinstance(configurable, Mapping):
                for key in ("model", "model_name"):
                    if isinstance(model := configurable.get(key), str) and model:
                        return model

    return None


def resolve_pricing(
    model: str,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> ModelPricing | None:
    """Resolve pricing by exact match first, then longest prefix match."""

    table: dict[str, ModelPricing] = {k.lower(): v for k, v in DEFAULT_PRICING.items()}
    if overrides:
        for key, value in overrides.items():
            table[key.lower()] = value

    normalized = model.strip().lower()
    if not normalized:
        return None
    if normalized in table:
        return table[normalized]

    # Strip provider prefixes like "openai/gpt-4.1-mini" if present.
    if "/" in normalized:
        tail = normalized.split("/", 1)[1]
        if tail in table:
            return table[tail]
        normalized = tail

    best_key: str | None = None
    for candidate in table:
        if normalized.startswith(candidate) and (
            best_key is None or len(candidate) > len(best_key)
        ):
            best_key = candidate
    return table[best_key] if best_key is not None else None


def estimate_cost_usd(
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> float:
    """Estimate USD cost from token counts and model name."""

    if not model or (input_tokens <= 0 and output_tokens <= 0):
        return 0.0
    pricing = resolve_pricing(model, overrides=overrides)
    if pricing is None:
        return 0.0
    cost = (input_tokens * pricing.input_per_1m + output_tokens * pricing.output_per_1m) / 1_000_000
    return round(cost, 8)


def enrich_usage(
    usage: Usage,
    *,
    request: Any = None,
    response: Any = None,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> Usage:
    """Fill in ``cost_usd`` automatically when tokens are known and cost is zero."""

    if usage.cost_usd > 0.0 or (usage.input_tokens == 0 and usage.output_tokens == 0):
        return usage
    model = extract_model_name(request, response)
    estimated = estimate_cost_usd(
        model,
        usage.input_tokens,
        usage.output_tokens,
        overrides=overrides,
    )
    if estimated <= 0.0:
        return usage
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=estimated,
    )
