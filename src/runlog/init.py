"""Project initialization helpers for ``runlog init``."""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from pathlib import Path

from runlog.errors import RunlogError


def _default_tool_section(root: Path, cassette_dir: Path) -> str:
    try:
        configured_dir = cassette_dir.relative_to(root).as_posix()
    except ValueError:
        configured_dir = cassette_dir.as_posix()
    return f"""
[tool.runlog]
mode = "replay"
cassette-dir = {json.dumps(configured_dir, ensure_ascii=False)}
strict = true
warn-cassette-kb = 256
history-limit = 20
"""


_DEFAULT_WORKFLOW = """name: Runlog Agent Regression

on:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  runlog:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --frozen
      - uses: nischay-chauhan/runlog@main
"""


@dataclass(frozen=True, slots=True)
class InitResult:
    """Files created or updated by ``init_project``."""

    cassette_dir: Path
    pyproject_updated: bool
    workflow_path: Path | None


def init_project(
    root: Path,
    *,
    cassette_dir: Path | None = None,
    with_action: bool = False,
    force: bool = False,
) -> InitResult:
    """Initialize Runlog configuration and cassette directory in ``root``."""

    project_root = root.resolve()
    target_dir = cassette_dir or (project_root / ".runlog" / "cassettes")
    if not target_dir.is_absolute():
        target_dir = project_root / target_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    gitkeep = target_dir / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.write_text("", encoding="utf-8")

    pyproject = project_root / "pyproject.toml"
    pyproject_updated = False
    if pyproject.is_file():
        raw = pyproject.read_text(encoding="utf-8")
        try:
            data = tomllib.loads(raw)
        except tomllib.TOMLDecodeError as exc:
            raise RunlogError(f"could not parse {pyproject}: {exc}") from exc
        has_runlog = isinstance(data.get("tool"), dict) and "runlog" in data["tool"]
        if not has_runlog:
            separator = "\n" if raw.endswith("\n") else "\n\n"
            pyproject.write_text(
                raw + separator + _default_tool_section(project_root, target_dir).lstrip(),
                encoding="utf-8",
            )
            pyproject_updated = True
    else:
        pyproject.write_text(
            '[project]\nname = "my-agent"\nversion = "0.1.0"\n'
            + _default_tool_section(project_root, target_dir),
            encoding="utf-8",
        )
        pyproject_updated = True

    workflow_path: Path | None = None
    if with_action:
        workflow_dir = project_root / ".github" / "workflows"
        workflow_dir.mkdir(parents=True, exist_ok=True)
        candidate = workflow_dir / "runlog.yml"
        if candidate.exists() and not force:
            raise RunlogError(f"{candidate} already exists; pass --force to overwrite")
        candidate.write_text(_DEFAULT_WORKFLOW, encoding="utf-8")
        workflow_path = candidate

    return InitResult(
        cassette_dir=target_dir,
        pyproject_updated=pyproject_updated,
        workflow_path=workflow_path,
    )
