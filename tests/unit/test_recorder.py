"""Recorder and replay semantics tests."""

from __future__ import annotations

import pytest

from runlog.cassette import Usage
from runlog.errors import ReplayMismatch, RunlogError
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


def _record_demo(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")
    with session.case("demo") as case:
        value = case.llm(
            name="fake",
            request={"prompt": "hi"},
            call=lambda: {"text": "hello"},
            usage=Usage(input_tokens=10, output_tokens=5, cost_usd=0.002),
        )
        rows = case.tool(
            name="sql",
            args={"query": "select 1"},
            call=lambda: [{"n": 1}],
        )
    session.assert_snapshot({"value": value, "rows": rows})


def test_record_then_replay_without_calling_the_network(store: CassetteStore) -> None:
    _record_demo(store)

    def boom() -> dict[str, str]:
        raise AssertionError("the real LLM was called during replay")

    replay = RunlogSession(store, mode="replay")
    with replay.case("demo") as case:
        value = case.llm(name="fake", request={"prompt": "hi"}, call=boom)
        rows = case.tool(name="sql", args={"query": "select 1"}, call=boom)
    replay.assert_snapshot({"value": value, "rows": rows})

    assert value == {"text": "hello"}
    assert rows == [{"n": 1}]


def test_recorded_metrics_are_aggregated(store: CassetteStore) -> None:
    _record_demo(store)
    cassette = store.load("demo")

    assert cassette.metrics.cost_usd == 0.002
    assert cassette.metrics.duration_ms >= 0
    assert cassette.steps[0].usage.input_tokens == 10


def test_replay_rejects_a_changed_request(store: CassetteStore) -> None:
    _record_demo(store)
    replay = RunlogSession(store, mode="replay")

    with pytest.raises(ReplayMismatch, match="request changed"), replay.case("demo") as case:
        case.llm(name="fake", request={"prompt": "different"}, call=lambda: {})


def test_replay_rejects_a_missing_step(store: CassetteStore) -> None:
    _record_demo(store)
    replay = RunlogSession(store, mode="replay")

    with pytest.raises(ReplayMismatch, match="only has"), replay.case("demo") as case:
        case.llm(name="fake", request={"prompt": "hi"}, call=lambda: {})
        case.tool(name="sql", args={"query": "select 1"}, call=lambda: [])
        case.llm(name="fake", request={"prompt": "again"}, call=lambda: {})


def test_replay_rejects_unused_recorded_steps(store: CassetteStore) -> None:
    _record_demo(store)
    replay = RunlogSession(store, mode="replay")

    with pytest.raises(ReplayMismatch, match="replayed 0 of 2"), replay.case("demo"):
        pass


def test_non_strict_replay_allows_unused_steps(store: CassetteStore) -> None:
    _record_demo(store)
    replay = RunlogSession(store, mode="replay", strict=False)

    with replay.case("demo"):
        pass


def test_snapshot_mismatch_shows_a_diff(store: CassetteStore) -> None:
    _record_demo(store)
    replay = RunlogSession(store, mode="replay")

    with replay.case("demo") as case:
        value = case.llm(name="fake", request={"prompt": "hi"}, call=lambda: {})
        case.tool(name="sql", args={"query": "select 1"}, call=lambda: [])

    with pytest.raises(AssertionError, match="snapshot mismatch") as excinfo:
        replay.assert_snapshot({"value": value, "rows": []})
    assert "recorded" in str(excinfo.value)
    assert "actual" in str(excinfo.value)


def test_redacts_secret_keys_and_regex_matches(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record", redact=[r"sk-[A-Za-z0-9]+"])
    with session.case("demo") as case:
        case.llm(
            name="fake",
            request={
                "api_key": "super-secret",
                "prompt": "use sk-abc123 to answer",
            },
            call=lambda: {"text": "ok"},
        )

    cassette = store.load("demo")
    request = cassette.steps[0].request
    assert request["api_key"] == "[REDACTED]"
    assert "sk-abc123" not in request["prompt"]
    assert "[REDACTED]" in request["prompt"]


def test_serialize_callback_controls_the_recorded_response(store: CassetteStore) -> None:
    class Response:
        def __init__(self) -> None:
            self.text = "hello"

    session = RunlogSession(store, mode="record")
    with session.case("demo") as case:
        result = case.llm(
            name="fake",
            request={"prompt": "hi"},
            call=Response,
            serialize=lambda response: {"text": response.text},
        )

    assert isinstance(result, Response)
    assert store.load("demo").steps[0].response == {"text": "hello"}


def test_off_mode_explains_how_to_enable_it(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="off")

    with pytest.raises(RunlogError, match="disabled"), session.case("demo"):
        pass


def test_invalid_case_name_is_rejected(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")

    with pytest.raises(RunlogError, match="invalid case name"), session.case("../escape"):
        pass


def test_a_failed_case_is_not_saved(store: CassetteStore) -> None:
    session = RunlogSession(store, mode="record")

    with pytest.raises(RuntimeError, match="boom"), session.case("demo") as case:
        case.llm(name="fake", request={}, call=lambda: {"ok": True})
        raise RuntimeError("boom")

    assert not store.exists("demo")
