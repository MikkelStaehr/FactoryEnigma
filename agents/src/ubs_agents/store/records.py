"""Rows of the run database. Each model is one table (see schema.sql)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def now() -> datetime:
    return datetime.now(UTC)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


RunStatus = Literal["running", "completed", "budget_exhausted", "account_blocked", "failed"]


class RunRecord(Record):
    id: str
    scenario: str
    seed: int
    status: RunStatus = "running"
    max_usd: float
    spent_usd: float = 0.0
    target_rounds: int  # rounds to play in total (from the scenario's first round)
    start_round: int
    last_completed_round: int | None = None
    log_language: str
    config: dict[str, Any]
    note: str | None = None
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class RoundRecord(Record):
    run_id: str
    round: int
    mode: Literal["full", "light"]
    mode_reason: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    web_search_requests: int
    notebook: dict[str, Any]
    # After the round: the controller's reserve for estimated prices, and the capex
    # budget left free after it (SPEC.md#agent-team). None in rounds saved before them.
    reserve_eur: float | None = None
    free_after_reserve_eur: float | None = None
    started_at: datetime
    finished_at: datetime = Field(default_factory=now)


class RoundReportRecord(Record):
    run_id: str
    round: int
    report: dict[str, Any]


class MessageRecord(Record):
    run_id: str
    round: int
    stage: str
    agent_id: str
    role: str
    attempt: int
    model: str
    content: dict[str, Any]  # task, submission or error
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    web_search_requests: int = 0
    web_fetch_requests: int = 0
    cost_usd: float = 0.0
    created_at: datetime = Field(default_factory=now)


DecisionStatus = Literal[
    "applied",  # passed to the simulator and accepted
    "rejected_by_project_manager",
    "rejected_by_controller",
    "rejected_by_validation",
    "rejected_by_simulator",
]


class DecisionRecord(Record):
    run_id: str
    round: int
    seq: int
    action: str | None
    payload: dict[str, Any]
    proposed_by: list[str]
    status: DecisionStatus
    reason: str


class LogEntryRecord(Record):
    run_id: str
    round: int
    section: str
    language: str
    content: str


class DecisionLogRecord(Record):
    """A round's structured decision log (ubs_agents.decision_log.DecisionLog)."""

    run_id: str
    round: int
    data: dict[str, Any]
    created_at: datetime = Field(default_factory=now)


class SourceRecord(Record):
    run_id: str
    round: int
    agent_id: str
    url: str
    title: str | None
    kind: str
    used_for: str | None = None  # None: retrieved but not cited
