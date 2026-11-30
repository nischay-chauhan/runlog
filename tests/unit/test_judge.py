from __future__ import annotations

import builtins
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from runlog.cassette import Cassette
from runlog.cli import main
from runlog.errors import RunlogError
from runlog.judge import JudgeResult, judge_outputs
from runlog.storage import CassetteStore


def _fake_openai_module(content: str) -> SimpleNamespace:
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message)
    response = SimpleNamespace(choices=[choice])
    completions = MagicMock()
    completions.create.return_value = response
    chat = SimpleNamespace(completions=completions)
    client = SimpleNamespace(chat=chat)
    return SimpleNamespace(OpenAI=MagicMock(return_value=client))


def test_judge_outputs_equivalent() -> None:
    fake = _fake_openai_module(json.dumps({"score": 0.95, "reasoning": "same facts"}))
    with patch.dict(sys.modules, {"openai": fake}):
        result = judge_outputs("Refunded $10", "The refund was $10.00")
    assert result.equivalent is True
    assert result.score == 0.95
    assert result.reasoning == "same facts"


def test_judge_outputs_not_equivalent() -> None:
    fake = _fake_openai_module(json.dumps({"score": 0.4, "reasoning": "different amounts"}))
    with patch.dict(sys.modules, {"openai": fake}):
        result = judge_outputs("Refunded $10", "Refunded $50", threshold=0.8)
    assert result.equivalent is False
    assert result.score == 0.4


def test_judge_custom_threshold() -> None:
    fake = _fake_openai_module(json.dumps({"score": 0.7, "reasoning": "close"}))
    with patch.dict(sys.modules, {"openai": fake}):
        result = judge_outputs("a", "b", threshold=0.6)
    assert result.equivalent is True


def test_judge_result_to_dict() -> None:
    res = JudgeResult(
        score=0.9,
        reasoning="ok",
        model="gpt-4o-mini",
        recorded_output="x",
        new_output="y",
        equivalent=True,
        threshold=0.8,
    )
    data = res.to_dict()
    assert set(data.keys()) == {
        "score",
        "reasoning",
        "model",
        "recorded_output",
        "new_output",
        "equivalent",
        "threshold",
    }


def test_judge_missing_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def blocked_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "openai":
            raise ImportError("no openai")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "openai", raising=False)
    monkeypatch.setattr(builtins, "__import__", blocked_import)
    with pytest.raises(RunlogError, match="openai package required"):
        judge_outputs("a", "b")


def test_judge_bad_json_response() -> None:
    fake = _fake_openai_module("not valid json")
    with (
        patch.dict(sys.modules, {"openai": fake}),
        pytest.raises(RunlogError, match="invalid JSON"),
    ):
        judge_outputs("a", "b")


def test_judge_score_clamped_to_unit_interval() -> None:
    fake = _fake_openai_module(json.dumps({"score": 1.5, "reasoning": "clamped"}))
    with patch.dict(sys.modules, {"openai": fake}):
        result = judge_outputs("a", "b", api_key="k", base_url="https://example.test")
    assert result.score == 1.0


def test_cli_judge_equivalent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    CassetteStore(tmp_path).save(Cassette(case="demo", output="expected"))
    mocked = JudgeResult(
        score=0.92,
        reasoning="equivalent",
        model="gpt-4o-mini",
        recorded_output="expected",
        new_output="foo",
        equivalent=True,
        threshold=0.8,
    )
    with patch("runlog.cli.judge_outputs", return_value=mocked):
        code = main(["judge", "demo", "--dir", str(tmp_path), "--new-output", "foo"])
    assert code == 0
    assert "equivalent: yes" in capsys.readouterr().out


def test_cli_judge_not_equivalent(tmp_path: Path) -> None:
    CassetteStore(tmp_path).save(Cassette(case="demo", output="expected"))
    mocked = JudgeResult(
        score=0.3,
        reasoning="mismatch",
        model="gpt-4o-mini",
        recorded_output="expected",
        new_output="bar",
        equivalent=False,
        threshold=0.8,
    )
    with patch("runlog.cli.judge_outputs", return_value=mocked):
        code = main(["judge", "demo", "--dir", str(tmp_path), "--new-output", "bar"])
    assert code == 1


def test_cli_judge_json_and_missing_new_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    CassetteStore(tmp_path).save(Cassette(case="demo", output="expected"))
    assert main(["judge", "demo", "--dir", str(tmp_path)]) == 1
    capsys.readouterr()

    mocked = JudgeResult(
        score=0.85,
        reasoning="good",
        model="gpt-4o-mini",
        recorded_output="expected",
        new_output="foo",
        equivalent=True,
        threshold=0.8,
    )
    with patch("runlog.cli.judge_outputs", return_value=mocked):
        code = main(["judge", "demo", "--dir", str(tmp_path), "--new-output", "foo", "--json"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["score"] == 0.85
