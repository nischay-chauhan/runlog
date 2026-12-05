from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from runlog.cli import main
from runlog.errors import RunlogError
from runlog.init import init_project


def test_init_project_creates_pyproject_and_cassette_dir(tmp_path: Path) -> None:
    result = init_project(tmp_path)
    assert result.pyproject_updated is True
    assert (tmp_path / ".runlog" / "cassettes" / ".gitkeep").is_file()
    parsed = tomllib.loads((tmp_path / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["tool"]["runlog"]["mode"] == "replay"
    assert parsed["tool"]["runlog"]["history-limit"] == 20


def test_init_project_appends_to_existing_pyproject_and_is_idempotent(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "app"\n', encoding="utf-8")
    first = init_project(tmp_path)
    assert first.pyproject_updated is True
    second = init_project(tmp_path)
    assert second.pyproject_updated is False


def test_init_project_custom_dir_writes_matching_config(tmp_path: Path) -> None:
    result = init_project(tmp_path, cassette_dir=Path("fixtures/cassettes"))
    assert result.cassette_dir == tmp_path / "fixtures" / "cassettes"
    parsed = tomllib.loads((tmp_path / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["tool"]["runlog"]["cassette-dir"] == "fixtures/cassettes"


def test_init_project_with_action_and_force(tmp_path: Path) -> None:
    res = init_project(tmp_path, with_action=True)
    assert res.workflow_path is not None
    assert res.workflow_path.is_file()
    with pytest.raises(RunlogError, match="already exists"):
        init_project(tmp_path, with_action=True)
    forced = init_project(tmp_path, with_action=True, force=True)
    assert forced.workflow_path == res.workflow_path


def test_cli_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    code = main(["init", "--with-action"])
    assert code == 0
    out = capsys.readouterr().out
    assert "updated pyproject.toml" in out
    assert "runlog.yml" in out
