"""Cassette schema and serialization tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from runlog.cassette import Cassette, Step, Usage, hash_request, jsonable, validate_case_name
from runlog.errors import CassetteError


def test_hash_is_independent_of_key_order() -> None:
    assert hash_request({"a": 1, "b": 2}) == hash_request({"b": 2, "a": 1})


def test_hash_changes_when_a_value_changes() -> None:
    assert hash_request({"a": 1}) != hash_request({"a": 2})


def test_hash_is_stable_for_nested_values() -> None:
    payload = {"messages": [{"role": "user", "content": "hi"}], "temperature": 0}
    assert hash_request(payload) == hash_request(payload)


def test_invalid_case_names_are_rejected() -> None:
    for name in ("../escape", "with/slash", "", ".hidden", "a" * 129):
        with pytest.raises(ValidationError):
            Cassette(case=name)


def test_validate_case_name_accepts_normal_names() -> None:
    assert validate_case_name("refund_question.v2") == "refund_question.v2"


def test_add_step_requires_contiguous_indices() -> None:
    cassette = Cassette(case="demo")
    cassette.add_step(Step(index=0, type="llm", name="fake", request_hash="sha256:x"))
    with pytest.raises(CassetteError, match="expected 1"):
        cassette.add_step(Step(index=2, type="tool", name="sql", request_hash="sha256:y"))


def test_round_trip_preserves_the_cassette() -> None:
    cassette = Cassette(case="demo", input={"q": "hi"})
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="fake",
            request_hash="sha256:x",
            request={"q": "hi"},
            response={"text": "hello"},
            usage=Usage(input_tokens=3, output_tokens=2, cost_usd=0.001),
            duration_ms=12.5,
        )
    )
    cassette.output = {"answer": "hello"}
    cassette.recompute_metrics()

    loaded = Cassette.from_json(cassette.to_json())
    assert loaded == cassette
    assert loaded.metrics.cost_usd == 0.001


def test_unsupported_schema_version_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unsupported cassette schema_version"):
        Cassette(case="demo", schema_version=99)


def test_jsonable_handles_sdk_objects_and_sets() -> None:
    class FakeResponse:
        def model_dump(self) -> dict[str, int]:
            return {"value": 1}

    result = jsonable({"response": FakeResponse(), "items": {1, 2}})
    assert result["response"] == {"value": 1}
    assert sorted(result["items"]) == [1, 2]


def test_jsonable_falls_back_to_strings() -> None:
    assert jsonable(object()).startswith("<object object at")
