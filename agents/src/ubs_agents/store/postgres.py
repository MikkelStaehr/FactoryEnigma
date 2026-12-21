"""Postgres store (Supabase): connect with SUPABASE_DB_URL; tables from schema.sql."""

from __future__ import annotations

from pathlib import Path
from typing import Any, TypeVar

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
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

SCHEMA = Path(__file__).with_name("schema.sql")
R = TypeVar("R", bound=BaseModel)

_JSON_FIELDS = {"config", "notebook", "report", "content", "payload", "proposed_by", "data"}


def _values(record: BaseModel) -> dict[str, Any]:
    data = record.model_dump(mode="json")
    plain = record.model_dump()
    return {k: Jsonb(data[k]) if k in _JSON_FIELDS else plain[k] for k in type(record).model_fields}


class PostgresStore:
    def __init__(self, url: str) -> None:
        self.url = url

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.url, row_factory=dict_row, autocommit=True)

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(SCHEMA.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ helpers

    def _insert(self, table: str, records: list[BaseModel], conflict: str | None = None) -> None:
        if not records:
            return
        columns = list(type(records[0]).model_fields)
        placeholders = ", ".join(f"%({c})s" for c in columns)
        sql = f"insert into {table} ({', '.join(columns)}) values ({placeholders})"
        if conflict:
            updates = ", ".join(f"{c} = excluded.{c}" for c in columns)
            sql += f" on conflict ({conflict}) do update set {updates}"
        with self._connect() as conn, conn.cursor() as cur:
            cur.executemany(sql, [_values(r) for r in records])

    def _select(self, sql: str, params: tuple[Any, ...], model: type[R]) -> list[R]:
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        fields = model.model_fields
        return [model.model_validate({k: v for k, v in row.items() if k in fields}) for row in rows]

    # ------------------------------------------------------------------ runs and rounds

    def save_run(self, run: RunRecord) -> None:
        self._insert("runs", [run], conflict="id")

    def get_run(self, run_id: str) -> RunRecord | None:
        rows = self._select("select * from runs where id = %s", (run_id,), RunRecord)
        return rows[0] if rows else None

    def save_round(self, record: RoundRecord) -> None:
        self._insert("rounds", [record], conflict="run_id, round")

    def get_round(self, run_id: str, round_: int) -> RoundRecord | None:
        rows = self._select(
            "select * from rounds where run_id = %s and round = %s", (run_id, round_), RoundRecord
        )
        return rows[0] if rows else None

    def save_state(self, run_id: str, round_: int, state: FactoryState) -> None:
        with self._connect() as conn:
            conn.execute(
                "update rounds set state_after = %s where run_id = %s and round = %s",
                (Jsonb(state.model_dump(mode="json")), run_id, round_),
            )

    def load_state(self, run_id: str, round_: int) -> FactoryState:
        with self._connect() as conn:
            row = conn.execute(
                "select state_after from rounds where run_id = %s and round = %s",
                (run_id, round_),
            ).fetchone()
        if row is None or row["state_after"] is None:
            raise KeyError(f"no saved state for run {run_id} round {round_}")
        return FactoryState.model_validate(row["state_after"])

    def save_report(self, record: RoundReportRecord) -> None:
        self._insert("round_reports", [record], conflict="run_id, round")

    def get_report(self, run_id: str, round_: int) -> RoundReportRecord | None:
        rows = self._select(
            "select * from round_reports where run_id = %s and round = %s",
            (run_id, round_),
            RoundReportRecord,
        )
        return rows[0] if rows else None

    # ------------------------------------------------------------------ append-only tables

    def add_messages(self, records: list[MessageRecord]) -> None:
        self._insert("messages", records)

    def add_decisions(self, records: list[DecisionRecord]) -> None:
        self._insert("decisions", records)

    def add_log_entries(self, records: list[LogEntryRecord]) -> None:
        self._insert("log_entries", records)

    def add_sources(self, records: list[SourceRecord]) -> None:
        self._insert("sources", records)

    def add_decision_logs(self, records: list[DecisionLogRecord]) -> None:
        self._insert("decision_log", records, conflict="run_id, round")

    def list_decision_logs(self, run_id: str, round_: int | None = None) -> list[DecisionLogRecord]:
        if round_ is None:
            return self._select(
                "select * from decision_log where run_id = %s order by round",
                (run_id,),
                DecisionLogRecord,
            )
        return self._select(
            "select * from decision_log where run_id = %s and round = %s",
            (run_id, round_),
            DecisionLogRecord,
        )

    def _list(self, table: str, model: type[R], run_id: str, round_: int | None) -> list[R]:
        if round_ is None:
            return self._select(
                f"select * from {table} where run_id = %s order by id", (run_id,), model
            )
        return self._select(
            f"select * from {table} where run_id = %s and round = %s order by id",
            (run_id, round_),
            model,
        )

    def list_messages(self, run_id: str, round_: int | None = None) -> list[MessageRecord]:
        return self._list("messages", MessageRecord, run_id, round_)

    def list_decisions(self, run_id: str, round_: int | None = None) -> list[DecisionRecord]:
        return self._list("decisions", DecisionRecord, run_id, round_)

    def list_log_entries(self, run_id: str, round_: int | None = None) -> list[LogEntryRecord]:
        return self._list("log_entries", LogEntryRecord, run_id, round_)

    def list_sources(self, run_id: str) -> list[SourceRecord]:
        return self._list("sources", SourceRecord, run_id, None)
