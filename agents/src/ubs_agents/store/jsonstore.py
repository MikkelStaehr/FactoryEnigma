"""Local fallback store: one JSONL file per table under runs/<run_id>/db/."""

from __future__ import annotations

from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from ubs_agents.store.records import (
    DecisionLogRecord,
    DecisionRecord,
    LogEntryRecord,
    MessageRecord,
    RoundRecord,
    RoundReportRecord,
    RunRecord,
    SourceRecord,
)
from ubs_sim import FactoryState

R = TypeVar("R", bound=BaseModel)


class JsonStore:
    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = Path(runs_dir)

    # ------------------------------------------------------------------ files

    def _db(self, run_id: str) -> Path:
        path = self.runs_dir / run_id / "db"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _append(self, run_id: str, table: str, records: list[BaseModel]) -> None:
        if not records:
            return
        with (self._db(run_id) / f"{table}.jsonl").open("a", encoding="utf-8") as fh:
            for record in records:
                fh.write(record.model_dump_json() + "\n")

    def _read(self, run_id: str, table: str, model: type[R]) -> list[R]:
        path = self.runs_dir / run_id / "db" / f"{table}.jsonl"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        return [model.model_validate_json(line) for line in lines if line.strip()]

    # ------------------------------------------------------------------ runs and rounds

    def save_run(self, run: RunRecord) -> None:
        self._append(run.id, "runs", [run])  # newest line wins

    def get_run(self, run_id: str) -> RunRecord | None:
        runs = self._read(run_id, "runs", RunRecord)
        return runs[-1] if runs else None

    def save_round(self, record: RoundRecord) -> None:
        self._append(record.run_id, "rounds", [record])

    def get_round(self, run_id: str, round_: int) -> RoundRecord | None:
        rounds = [r for r in self._read(run_id, "rounds", RoundRecord) if r.round == round_]
        return rounds[-1] if rounds else None

    def save_state(self, run_id: str, round_: int, state: FactoryState) -> None:
        path = self.runs_dir / run_id / "state"
        path.mkdir(parents=True, exist_ok=True)
        (path / f"after_round_{round_:02d}.json").write_text(
            state.model_dump_json(), encoding="utf-8"
        )

    def load_state(self, run_id: str, round_: int) -> FactoryState:
        path = self.runs_dir / run_id / "state" / f"after_round_{round_:02d}.json"
        return FactoryState.model_validate_json(path.read_text(encoding="utf-8"))

    def save_report(self, record: RoundReportRecord) -> None:
        self._append(record.run_id, "round_reports", [record])

    def get_report(self, run_id: str, round_: int) -> RoundReportRecord | None:
        reports = self._read(run_id, "round_reports", RoundReportRecord)
        matches = [r for r in reports if r.round == round_]
        return matches[-1] if matches else None

    # ------------------------------------------------------------------ append-only tables

    def add_messages(self, records: list[MessageRecord]) -> None:
        for run_id in {r.run_id for r in records}:
            self._append(run_id, "messages", [r for r in records if r.run_id == run_id])

    def add_decisions(self, records: list[DecisionRecord]) -> None:
        for run_id in {r.run_id for r in records}:
            self._append(run_id, "decisions", [r for r in records if r.run_id == run_id])

    def add_log_entries(self, records: list[LogEntryRecord]) -> None:
        for run_id in {r.run_id for r in records}:
            self._append(run_id, "log_entries", [r for r in records if r.run_id == run_id])

    def add_sources(self, records: list[SourceRecord]) -> None:
        for run_id in {r.run_id for r in records}:
            self._append(run_id, "sources", [r for r in records if r.run_id == run_id])

    def add_decision_logs(self, records: list[DecisionLogRecord]) -> None:
        for run_id in {r.run_id for r in records}:
            self._append(run_id, "decision_log", [r for r in records if r.run_id == run_id])

    def list_decision_logs(self, run_id: str, round_: int | None = None) -> list[DecisionLogRecord]:
        """The rows, a round's newest last (a backfill appends a newer row)."""
        rows = self._read(run_id, "decision_log", DecisionLogRecord)
        return [r for r in rows if round_ is None or r.round == round_]

    def list_messages(self, run_id: str, round_: int | None = None) -> list[MessageRecord]:
        rows = self._read(run_id, "messages", MessageRecord)
        return [r for r in rows if round_ is None or r.round == round_]

    def list_decisions(self, run_id: str, round_: int | None = None) -> list[DecisionRecord]:
        rows = self._read(run_id, "decisions", DecisionRecord)
        return [r for r in rows if round_ is None or r.round == round_]

    def list_log_entries(self, run_id: str, round_: int | None = None) -> list[LogEntryRecord]:
        rows = self._read(run_id, "log_entries", LogEntryRecord)
        return [r for r in rows if round_ is None or r.round == round_]

    def list_sources(self, run_id: str) -> list[SourceRecord]:
        return self._read(run_id, "sources", SourceRecord)

    def row_counts(self, run_id: str) -> dict[str, int]:
        """Rows per table (for the CLI summary)."""
        db = self.runs_dir / run_id / "db"
        return {
            p.stem: len(p.read_text(encoding="utf-8").splitlines())
            for p in sorted(db.glob("*.jsonl"))
        }
