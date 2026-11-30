"""Filesystem storage for cassettes.

Cassettes live as one JSON file per case under a configurable directory. Writes
are atomic so an interrupted test run cannot leave a half-written cassette.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from runlog.cassette import Cassette, validate_case_name
from runlog.errors import CassetteError, CassetteNotFound
from runlog.history import HistoryStore


@dataclass(frozen=True, slots=True)
class CassetteSummary:
    """Lightweight metadata for listing cassettes without loading every step."""

    case: str
    path: Path
    created_at: datetime
    steps: int
    cost_usd: float


class CassetteStore:
    """Read and write cassettes under a directory."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def history_store(self) -> HistoryStore:
        """Return a ``HistoryStore`` rooted in the same cassette directory."""

        return HistoryStore(self.root)

    def path_for(self, case: str) -> Path:
        """Return the JSON path for a case, rejecting unsafe names."""

        try:
            safe_case = validate_case_name(case)
        except ValueError as exc:
            raise CassetteError(str(exc)) from exc
        return self.root / f"{safe_case}.json"

    def exists(self, case: str) -> bool:
        """Return whether a cassette exists for ``case``."""

        return self.path_for(case).is_file()

    def save(self, cassette: Cassette) -> Path:
        """Atomically write a cassette and return its path."""

        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path_for(cassette.case)
        temporary = path.with_name(f".{path.name}.tmp")
        try:
            temporary.write_text(cassette.to_json() + "\n", encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            raise CassetteError(f"could not write cassette {path}: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)
        return path

    def load(self, case: str) -> Cassette:
        """Load a cassette or raise ``CassetteNotFound``."""

        path = self.path_for(case)
        if not path.is_file():
            raise CassetteNotFound(f"no cassette for case {case!r} at {path}")
        try:
            data = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CassetteError(f"could not read cassette {path}: {exc}") from exc
        try:
            return Cassette.from_json(data)
        except CassetteError as exc:
            raise CassetteError(f"{path}: {exc}") from exc

    def list(self) -> list[CassetteSummary]:
        """Return summaries for valid cassettes, newest first."""

        if not self.root.is_dir():
            return []
        summaries: list[CassetteSummary] = []
        for path in sorted(self.root.glob("*.json")):
            try:
                cassette = Cassette.from_json(path.read_text(encoding="utf-8"))
            except (OSError, CassetteError):
                continue
            summaries.append(
                CassetteSummary(
                    case=cassette.case,
                    path=path,
                    created_at=cassette.created_at,
                    steps=len(cassette.steps),
                    cost_usd=cassette.metrics.cost_usd,
                )
            )
        return sorted(summaries, key=lambda summary: summary.created_at, reverse=True)
