from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from runlog.cassette import Cassette, Step, Usage, hash_request
from runlog.cli import main
from runlog.config import load_config
from runlog.errors import CassetteError, CassetteNotFound, ConfigError
from runlog.history import HistoryStore
from runlog.recorder import RunlogSession
from runlog.storage import CassetteStore


def _make_cassette(
    case: str = "demo",
    *,
    created_at: datetime | None = None,
    prompt: str = "hi",
    output: str = "hello",
    in_tok: int = 10,
    out_tok: int = 5,
) -> Cassette:
    c = Cassette(
        case=case,
        created_at=created_at or datetime.now(UTC),
        output=output,
    )
    c.add_step(
        Step(
            index=0,
            type="llm",
            name="chat",
            request_hash=hash_request({"prompt": prompt}),
            request={"prompt": prompt},
            response={"text": output},
            usage=Usage(input_tokens=in_tok, output_tokens=out_tok, cost_usd=0.001),
            duration_ms=12.0,
        )
    )
    c.recompute_metrics(duration_ms=15.0)
    return c


def test_record_creates_history_entry(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    cassette = _make_cassette("alpha")
    recorded = store.record(cassette)
    assert recorded is not None
    assert recorded.is_file()
    entries = store.list("alpha")
    assert len(entries) == 1
    assert entries[0].case == "alpha"
    assert entries[0].steps == 1
    assert entries[0].input_tokens == 10
    assert entries[0].output_tokens == 5


def test_record_respects_limit(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(5):
        store.record(_make_cassette("alpha", created_at=base + timedelta(minutes=i)), limit=3)
    entries = store.list("alpha")
    assert len(entries) == 3


def test_record_disabled_when_limit_zero(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    result = store.record(_make_cassette("alpha"), limit=0)
    assert result is None
    assert not (tmp_path / ".history").exists()


def test_list_returns_entries_newest_first(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for offset in (0, 2, 1):
        store.record(
            _make_cassette(
                "alpha", created_at=base + timedelta(hours=offset), output=f"out-{offset}"
            )
        )
    entries = store.list("alpha")
    assert [e.timestamp for e in entries] == sorted((e.timestamp for e in entries), reverse=True)


def test_load_by_index(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    base = datetime(2026, 1, 1, tzinfo=UTC)
    store.record(_make_cassette("alpha", created_at=base, output="older"))
    store.record(_make_cassette("alpha", created_at=base + timedelta(seconds=5), output="newer"))
    assert store.load("alpha", 0).output == "newer"
    assert store.load("alpha", 1).output == "older"


def test_load_out_of_range_raises(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    store.record(_make_cassette("alpha"))
    with pytest.raises(CassetteNotFound):
        store.load("alpha", 5)


def test_invalid_case_name_rejected(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    with pytest.raises(CassetteError):
        store.list("../escape")


def test_history_entry_to_dict(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path)
    store.record(_make_cassette("alpha"))
    data = store.list("alpha")[0].to_dict()
    assert set(data.keys()) == {
        "case",
        "timestamp",
        "path",
        "steps",
        "llm_steps",
        "tool_steps",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "duration_ms",
    }


def test_session_archives_history_on_close(tmp_path: Path) -> None:
    store = CassetteStore(tmp_path)
    session = RunlogSession(store, mode="record", history_limit=5)
    with session.case("demo") as case:
        res = case.llm(name="m", request={"p": "1"}, call=lambda: "ok")
        case.assert_snapshot(res)
    assert len(store.history_store().list("demo")) == 1


def test_config_history_limit_parsed(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.runlog]\nhistory-limit = 5\n", encoding="utf-8")
    assert load_config(tmp_path).history_limit == 5


def test_config_history_limit_zero_allowed(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.runlog]\nhistory-limit = 0\n", encoding="utf-8")
    assert load_config(tmp_path).history_limit == 0


def test_config_history_limit_negative_rejected(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.runlog]\nhistory-limit = -1\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_cli_history_no_entries(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["history", "somecase", "--dir", str(tmp_path)])
    assert code == 0
    assert "no history" in capsys.readouterr().out


def test_cli_history_table_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = HistoryStore(tmp_path)
    store.record(_make_cassette("alpha", in_tok=12, out_tok=8))
    assert main(["history", "alpha", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "20 tok" in out

    assert main(["history", "alpha", "--dir", str(tmp_path), "--json"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert isinstance(parsed, list)
    assert len(parsed) == 1
    assert parsed[0]["case"] == "alpha"


def test_cli_history_diff(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cstore = CassetteStore(tmp_path)
    hstore = cstore.history_store()
    base = datetime(2026, 1, 1, tzinfo=UTC)
    older = _make_cassette("alpha", created_at=base, output="old-answer")
    newer = _make_cassette("alpha", created_at=base + timedelta(seconds=10), output="new-answer")
    hstore.record(older)
    cstore.save(newer)

    assert main(["history", "alpha", "--dir", str(tmp_path), "--diff", "0"]) == 0
    out = capsys.readouterr().out
    assert "Final output changed" in out
