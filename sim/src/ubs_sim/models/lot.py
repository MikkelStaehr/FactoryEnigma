"""Seed lots and their test history."""

from __future__ import annotations

from datetime import date
from typing import Self

from pydantic import Field, model_validator

from ubs_sim.enums import FlowStage, LotStatus, Origin
from ubs_sim.models.common import Id, SimModel


class TestResult(SimModel):
    """One germination test on a lot (simulation state, not tagged)."""

    __test__ = False  # not a pytest test class

    test_name: str
    after_stage: FlowStage
    started: date
    completed: date | None = None
    germination_pct: float | None = Field(default=None, ge=0, le=100)
    passed: bool | None = None

    @model_validator(mode="after")
    def _check_result(self) -> Self:
        if self.completed is not None and self.completed < self.started:
            raise ValueError(f"test {self.test_name!r} completed before it started")
        if self.completed is None and (self.passed is not None or self.germination_pct is not None):
            raise ValueError(f"test {self.test_name!r} has a result but is not completed")
        return self


class Lot(SimModel):
    """A lot of seed moving through the flow.

    ``stage`` is the lot's position in the flow; ``location_id`` is the line or
    buffer it occupies (None when not placed, e.g. shipped).
    """

    id: Id
    tons: float = Field(gt=0)
    genetic_line: str
    origin: Origin
    status: LotStatus
    stage: FlowStage
    location_id: Id | None = None
    needs_steeping: bool | None = None  # None until maturity/fungus is assessed
    test_history: list[TestResult] = []
