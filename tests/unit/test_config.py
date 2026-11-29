"""Configuration precedence and validation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from runlog.config import load_config
from runlog.errors import ConfigError


def test_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path)

    assert config.mode == "off"
    assert config.strict is True
    assert config.redact == ()
    assert config.cassette_dir == (tmp_path / ".runlog" / "cassettes").resolve()


def test_reads_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.runlog]\n"
        'mode = "record"\n'
        'cassette-dir = "fixtures/cassettes"\n'
        "strict = false\n"
        'redact = ["sk-[a-z]+"]\n',
        encoding="utf-8",
    )

    config = load_config(tmp_path)

    assert config.mode == "record"
    assert config.strict is False
    assert config.redact == ("sk-[a-z]+",)
    assert config.cassette_dir == (tmp_path / "fixtures" / "cassettes").resolve()


def test_environment_overrides_pyproject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.runlog]\nmode = "record"\n', encoding="utf-8")
    monkeypatch.setenv("RUNLOG_MODE", "replay")
    monkeypatch.setenv("RUNLOG_CASSETTE_DIR", str(tmp_path / "env-cassettes"))

    config = load_config(tmp_path)

    assert config.mode == "replay"
    assert config.cassette_dir == (tmp_path / "env-cassettes").resolve()


def test_explicit_arguments_win(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNLOG_MODE", "replay")

    config = load_config(
        tmp_path,
        mode="record",
        cassette_dir=tmp_path / "explicit",
        strict=False,
    )

    assert config.mode == "record"
    assert config.cassette_dir == (tmp_path / "explicit").resolve()
    assert config.strict is False


def test_invalid_mode_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.runlog]\nmode = "sometimes"\n', encoding="utf-8"
    )

    with pytest.raises(ConfigError, match="must be one of"):
        load_config(tmp_path)


def test_invalid_redact_regex_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.runlog]\nredact = ["("]\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="invalid regex"):
        load_config(tmp_path)


def test_invalid_strict_value_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.runlog]\nstrict = "yes"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="must be a boolean"):
        load_config(tmp_path)
