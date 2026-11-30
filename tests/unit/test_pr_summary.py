from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from runlog.cassette import Cassette, Step, Usage, hash_request
from runlog.cli import main
from runlog.pr_summary import (
    build_pr_summary,
    format_pr_summary_markdown,
    load_cassettes_from_dir,
    load_cassettes_from_git_ref,
)
from runlog.storage import CassetteStore


def _cassette(case: str, *, output: str = "ok", duplicate: bool = False) -> Cassette:
    c = Cassette(case=case, output=output)
    req = {"q": "hello"}
    c.add_step(
        Step(
            index=0,
            type="llm",
            name="chat",
            request_hash=hash_request(req),
            request=req,
            response={"text": output},
            usage=Usage(input_tokens=20, output_tokens=10, cost_usd=0.002),
            duration_ms=10.0,
        )
    )
    if duplicate:
        c.add_step(
            Step(
                index=1,
                type="llm",
                name="chat",
                request_hash=hash_request(req),
                request=req,
                response={"text": output},
                usage=Usage(input_tokens=20, output_tokens=10, cost_usd=0.002),
                duration_ms=10.0,
            )
        )
    c.recompute_metrics(duration_ms=20.0)
    return c


def test_build_pr_summary_tracks_added_removed_changed_unchanged() -> None:
    base = {
        "same": _cassette("same"),
        "changed": _cassette("changed", output="old"),
        "removed": _cassette("removed"),
    }
    head = {
        "same": _cassette("same"),
        "changed": _cassette("changed", output="new", duplicate=True),
        "added": _cassette("added"),
    }
    summary = build_pr_summary(base, head, base_label="main", head_label="pr")
    assert summary.added == ("added",)
    assert summary.removed == ("removed",)
    assert summary.unchanged == ("same",)
    assert len(summary.changed) == 1
    assert summary.has_changes is True
    assert summary.has_warnings is True

    md = format_pr_summary_markdown(summary)
    assert "<!-- runlog-pr-summary -->" in md
    assert "Added cases (1)" in md
    assert "Removed cases (1)" in md
    assert "Changed cases (1)" in md
    assert "Behavioral warnings" in md
    assert summary.to_dict()["has_changes"] is True


def test_load_cassettes_from_dir_ignores_invalid(tmp_path: Path) -> None:
    CassetteStore(tmp_path).save(_cassette("good"))
    (tmp_path / "broken.json").write_text("{bad", encoding="utf-8")
    loaded = load_cassettes_from_dir(tmp_path)
    assert list(loaded.keys()) == ["good"]
    assert load_cassettes_from_dir(tmp_path / "missing") == {}


def test_load_cassettes_from_git_ref_parses_mocked_git(tmp_path: Path) -> None:
    payload = _cassette("git_case").to_json()

    def fake_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "ls-tree":
            stdout = ".runlog/cassettes/git_case.json\n.runlog/cassettes/.history/old.json\n"
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout)
        return subprocess.CompletedProcess(cmd, 0, stdout=payload)

    with patch("runlog.pr_summary.subprocess.run", side_effect=fake_run):
        loaded = load_cassettes_from_git_ref(
            "HEAD~1", tmp_path / ".runlog" / "cassettes", repo_root=tmp_path
        )
    assert list(loaded.keys()) == ["git_case"]


def test_cli_pr_summary_base_dir_and_fail_on_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_dir = tmp_path / "base"
    head_dir = tmp_path / "head"
    CassetteStore(base_dir).save(_cassette("demo", output="v1"))
    CassetteStore(head_dir).save(_cassette("demo", output="v2", duplicate=True))

    out_file = tmp_path / "summary.md"
    code = main(
        [
            "pr-summary",
            "--dir",
            str(head_dir),
            "--base-dir",
            str(base_dir),
            "--out",
            str(out_file),
            "--fail-on-warnings",
        ]
    )
    assert code == 1
    assert "Runlog PR Summary" in out_file.read_text(encoding="utf-8")

    code_json = main(
        [
            "pr-summary",
            "--dir",
            str(head_dir),
            "--base-dir",
            str(base_dir),
            "--format",
            "json",
        ]
    )
    assert code_json == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["has_changes"] is True
