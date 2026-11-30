"""Offline model pricing and cost estimation tests."""

from __future__ import annotations

from runlog.cassette import Usage
from runlog.pricing import (
    ModelPricing,
    enrich_usage,
    estimate_cost_usd,
    extract_model_name,
    resolve_pricing,
)


def test_extract_model_name_from_openai_and_langchain_shapes() -> None:
    assert (
        extract_model_name(
            {"kwargs": {"model": "gpt-4.1-mini"}},
            {"model": "gpt-4.1-mini-2025-04-14"},
        )
        == "gpt-4.1-mini-2025-04-14"
    )
    assert extract_model_name({"kwargs": {"model": "gpt-4o"}}, None) == "gpt-4o"
    assert (
        extract_model_name(
            {"config": {"configurable": {"model_name": "claude-sonnet-4"}}},
            None,
        )
        == "claude-sonnet-4"
    )
    assert (
        extract_model_name(
            {},
            {"response_metadata": {"model_name": "gemini-2.5-flash"}},
        )
        == "gemini-2.5-flash"
    )
    assert extract_model_name({}, {}) is None


def test_resolve_pricing_uses_longest_prefix_and_overrides() -> None:
    mini = resolve_pricing("gpt-4.1-mini-2025-04-14")
    full = resolve_pricing("gpt-4.1-2025-04-14")
    prefixed = resolve_pricing("openai/gpt-4o-mini")
    assert mini is not None and full is not None and mini != full
    assert prefixed == resolve_pricing("gpt-4o-mini")
    assert resolve_pricing("unknown-local-model") is None

    custom = resolve_pricing(
        "local-llama-3",
        overrides={"local-llama": ModelPricing(0.2, 0.4)},
    )
    assert custom == ModelPricing(0.2, 0.4)


def test_enrich_usage_fills_cost_only_when_missing() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=500_000)
    enriched = enrich_usage(usage, request={"kwargs": {"model": "gpt-4.1-mini"}})
    # gpt-4.1-mini: 0.40/1M in + 1.60/1M out => 0.40 + 0.80 = 1.20
    assert enriched.cost_usd == 1.2

    explicit = Usage(input_tokens=100, output_tokens=50, cost_usd=0.99)
    assert enrich_usage(explicit, request={"kwargs": {"model": "gpt-4.1-mini"}}) == explicit
    assert estimate_cost_usd(None, 100, 100) == 0.0
