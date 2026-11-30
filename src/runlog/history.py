"""Run history storage and retrieval for Runlog cassettes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from runlog.cassette import Cassette, validate_case_name
from runlog.errors import CassetteError, CassetteNotFound


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Lightweight record of one archived cassette run."""

    case: str
    timestamp: datetime
    path: Path
    steps: int
    llm_steps: int
    tool_steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""

        return {
            "case": self.case,
            "timestamp": self.timestamp.isoformat(),
            "path": str(self.path),
            "steps": self.steps,
            "llm_steps": self.llm_steps,
            "tool_steps": self.tool_steps,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd,
            "duration_ms": self.duration_ms,
        }


def _entry_from_cassette(cassette: Cassette, path: Path) -> HistoryEntry:
    llm = sum(1 for s in cassette.steps if s.type == "llm")
    tool = sum(1 for s in cassette.steps if s.type == "tool")
    in_tok = sum(s.usage.input_tokens for s in cassette.steps)
    out_tok = sum(s.usage.output_tokens for s in cassette.steps)
    return HistoryEntry(
        case=cassette.case,
        timestamp=cassette.created_at,
        path=path,
        steps=len(cassette.steps),
        llm_steps=llm,
        tool_steps=tool,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=cassette.metrics.cost_usd,
        duration_ms=cassette.metrics.duration_ms,
    )


class HistoryStore:
    """Archive and retrieve past cassette runs under a versioned history directory."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _history_dir(self, case: str) -> Path:
        try:
            safe_case = validate_case_name(case)
        except ValueError as exc:
            raise CassetteError(str(exc)) from exc
        return self.root / ".history" / safe_case

    def record(self, cassette: Cassette, *, limit: int = 20) -> Path | None:
        """Copy ``cassette`` into the history dir and prune old entries.

        Returns the archived path, or ``None`` if ``limit`` is 0 (disabled).
        """

        if limit == 0:
            return None

        history_dir = self._history_dir(cassette.case)
        history_dir.mkdir(parents=True, exist_ok=True)

        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        dest = history_dir / f"{ts}.json"
        dest.write_text(cassette.to_json() + "\n", encoding="utf-8")

        existing = sorted(history_dir.glob("*.json"))
        if len(existing) > limit:
            for old in existing[: len(existing) - limit]:
                old.unlink(missing_ok=True)

        return dest

    def list(self, case: str) -> list[HistoryEntry]:
        """Return history entries for ``case``, newest first."""

        history_dir = self._history_dir(case)
        if not history_dir.is_dir():
            return []

        entries: list[HistoryEntry] = []
        for path in sorted(history_dir.glob("*.json")):
            try:
                cassette = Cassette.from_json(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            entries.append(_entry_from_cassette(cassette, path))

        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries

    def load(self, case: str, index: int) -> Cassette:
        """Load the ``index``-th history entry (0 = newest).

        Raises ``CassetteNotFound`` when ``index`` is out of range.
        """

        entries = self.list(case)
        if index >= len(entries) or index < 0:
            raise CassetteNotFound(
                f"history index {index} out of range for case {case!r} ({len(entries)} entries)"
            )
        path = entries[index].path
        return Cassette.from_json(path.read_text(encoding="utf-8"))
