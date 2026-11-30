"""Configuration loading for Runlog.

Precedence, highest first:

1. explicit arguments (CLI flags / pytest options)
2. environment variables
3. ``[tool.runlog]`` in the nearest ``pyproject.toml``
4. built-in defaults
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from runlog.errors import ConfigError
from runlog.pricing import ModelPricing

Mode = Literal["off", "record", "replay", "update"]
MODES: tuple[Mode, ...] = ("off", "record", "replay", "update")
DEFAULT_CASSETTE_DIR = Path(".runlog") / "cassettes"
DEFAULT_WARN_CASSETTE_KB = 256
ENV_MODE = "RUNLOG_MODE"
ENV_CASSETTE_DIR = "RUNLOG_CASSETTE_DIR"


@dataclass(frozen=True, slots=True)
class Config:
    """Resolved Runlog configuration."""

    cassette_dir: Path = DEFAULT_CASSETTE_DIR
    mode: Mode = "off"
    strict: bool = True
    redact: tuple[str, ...] = ()
    project_root: Path = Path()
    warn_cassette_kb: int = DEFAULT_WARN_CASSETTE_KB
    max_cassette_kb: int | None = None
    pricing: tuple[tuple[str, ModelPricing], ...] = ()
    history_limit: int = 20

    def pricing_map(self) -> dict[str, ModelPricing]:
        """Return custom pricing overrides as a mapping."""

        return dict(self.pricing)


def _find_pyproject(start: Path) -> Path | None:
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        pyproject = candidate / "pyproject.toml"
        if pyproject.is_file():
            return pyproject
    return None


def _read_tool_config(pyproject: Path) -> dict[str, Any]:
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"could not read {pyproject}: {exc}") from exc
    tool = data.get("tool", {})
    if not isinstance(tool, dict):
        return {}
    runlog = tool.get("runlog", {})
    return runlog if isinstance(runlog, dict) else {}


def _parse_mode(value: object, *, source: str) -> Mode:
    if not isinstance(value, str) or value not in MODES:
        raise ConfigError(f"{source} must be one of {MODES}, got {value!r}")
    return value


def _parse_positive_int(value: object, *, source: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{source} must be a positive integer, got {value!r}")
    return value


def _parse_non_negative_int(value: object, *, source: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"{source} must be a non-negative integer, got {value!r}")
    return value


def _parse_pricing(raw: object) -> tuple[tuple[str, ModelPricing], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise ConfigError("[tool.runlog.pricing] must be a table of model prices")
    parsed: list[tuple[str, ModelPricing]] = []
    for model, entry in raw.items():
        if not isinstance(model, str) or not model.strip() or not isinstance(entry, dict):
            raise ConfigError(
                f"[tool.runlog.pricing.{model}] must be a table with 'input' and 'output'"
            )
        inp = entry.get("input")
        out = entry.get("output")
        if (
            isinstance(inp, bool)
            or isinstance(out, bool)
            or not isinstance(inp, (int, float))
            or not isinstance(out, (int, float))
            or inp < 0
            or out < 0
        ):
            raise ConfigError(
                f"[tool.runlog.pricing.{model}] 'input' and 'output' must be non-negative numbers"
            )
        parsed.append((model.strip(), ModelPricing(float(inp), float(out))))
    return tuple(parsed)


def load_config(
    start: Path | str | None = None,
    *,
    mode: Mode | None = None,
    cassette_dir: Path | str | None = None,
    strict: bool | None = None,
) -> Config:
    """Resolve configuration starting from ``start`` (defaults to cwd)."""

    root = Path.cwd() if start is None else Path(start)
    pyproject = _find_pyproject(root)
    project_root = pyproject.parent if pyproject is not None else root.resolve()
    raw = _read_tool_config(pyproject) if pyproject is not None else {}

    selected_mode = _parse_mode(raw.get("mode", "off"), source="[tool.runlog].mode")
    if env_mode := os.environ.get(ENV_MODE):
        selected_mode = _parse_mode(env_mode, source=ENV_MODE)
    if mode is not None:
        selected_mode = _parse_mode(mode, source="mode")

    configured_dir = raw.get("cassette-dir", str(DEFAULT_CASSETTE_DIR))
    if not isinstance(configured_dir, str):
        raise ConfigError("[tool.runlog].cassette-dir must be a string")
    selected_dir = Path(configured_dir)
    if env_dir := os.environ.get(ENV_CASSETTE_DIR):
        selected_dir = Path(env_dir)
    if cassette_dir is not None:
        selected_dir = Path(cassette_dir)
    if not selected_dir.is_absolute():
        selected_dir = project_root / selected_dir

    configured_strict = raw.get("strict", True)
    if not isinstance(configured_strict, bool):
        raise ConfigError("[tool.runlog].strict must be a boolean")
    selected_strict = configured_strict if strict is None else strict

    raw_redact = raw.get("redact", [])
    if not isinstance(raw_redact, list) or not all(
        isinstance(pattern, str) for pattern in raw_redact
    ):
        raise ConfigError("[tool.runlog].redact must be a list of regex strings")
    for pattern in raw_redact:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(
                f"[tool.runlog].redact contains invalid regex {pattern!r}: {exc}"
            ) from exc

    warn_kb = DEFAULT_WARN_CASSETTE_KB
    if "warn-cassette-kb" in raw:
        warn_kb = _parse_positive_int(
            raw["warn-cassette-kb"], source="[tool.runlog].warn-cassette-kb"
        )

    max_kb: int | None = None
    if "max-cassette-kb" in raw:
        max_kb = _parse_positive_int(raw["max-cassette-kb"], source="[tool.runlog].max-cassette-kb")

    pricing = _parse_pricing(raw.get("pricing"))

    history_limit = 20
    if "history-limit" in raw:
        history_limit = _parse_non_negative_int(
            raw["history-limit"], source="[tool.runlog].history-limit"
        )

    return Config(
        cassette_dir=selected_dir.resolve(),
        mode=selected_mode,
        strict=selected_strict,
        redact=tuple(raw_redact),
        project_root=project_root,
        warn_cassette_kb=warn_kb,
        max_cassette_kb=max_kb,
        pricing=pricing,
        history_limit=history_limit,
    )
