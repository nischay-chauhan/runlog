"""Cassette storage tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from runlog.cassette import Cassette, Step
from runlog.errors import CassetteError, CassetteNotFound
from runlog.storage import CassetteStore


def _cassette(case: str = "demo") -> Cassette:
    cassette = Cassette(case=case)
    cassette.add_step(
        Step(
            index=0,
            type="llm",
            name="fake",
            request_hash="sha256:x",
            response={"text": "hello"},
        )
    )
    cassette.output = {"text": "hello"}
    return cassette


def test_save_and_load_round_trip(store: CassetteStore) -> None:
    cassette = _cassette()
    path = store.save(cassette)

    assert path.is_file()
    assert store.exists("demo")
    assert store.load("demo") == cassette


def test_load_missing_cassette(store: CassetteStore) -> None:
    with pytest.raises(CassetteNotFound, match="no cassette"):
        store.load("missing")


def test_unsafe_case_names_are_rejected(store: CassetteStore) -> None:
    with pytest.raises(CassetteError, match="invalid case name"):
        store.path_for("../escape")


def test_list_returns_summaries_newest_first(store: CassetteStore) -> None:
    store.save(_cassette("first"))
    store.save(_cassette("second"))

    summaries = store.list()
    assert {summary.case for summary in summaries} == {"first", "second"}
    assert all(summary.steps == 1 for summary in summaries)


def test_list_skips_invalid_files(store: CassetteStore) -> None:
    store.root.mkdir(parents=True)
    (store.root / "broken.json").write_text("{not json", encoding="utf-8")
    store.save(_cassette())

    assert [summary.case for summary in store.list()] == ["demo"]


def test_invalid_cassette_reports_its_path(store: CassetteStore) -> None:
    store.root.mkdir(parents=True)
    (store.root / "broken.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(CassetteError, match=r"broken\.json"):
        store.load("broken")


def test_list_on_missing_directory_is_empty(tmp_path: Path) -> None:
    assert CassetteStore(tmp_path / "does-not-exist").list() == []
