"""Seed lots and their test history."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Self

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
    """A lot of seed moving through the flow (simulation state, not tagged).

    * ``stage`` - the step the lot is being processed in, or the last stage it completed.
    * ``location_id`` - the line or buffer it occupies. None means: on a legacy line
      (when processing), in the implicit store after ``stage`` (legacy storage or a
      direct hand-over), or shipped.
    * ``tons`` - current mass; changes with each step's mass yield.
    * ``intake_raw_t`` - harvested raw tons the lot arrived with; never changes. The
      campaign measure and the legacy lines count it (SPEC.md#campaign).
    * ``raw_t`` - the raw material still in the lot, in harvested-ton equivalents: it
      falls only with process loss, the good seed a step loses (SPEC.md#lot-quality).
    * ``progress`` - share of the current step done (only while processing).
    * ``available_at`` - end of the current germination hold.
    """

    id: Id
    tons: float = Field(gt=0)
    intake_raw_t: float = Field(gt=0)
    raw_t: float = Field(gt=0)
    genetic_line: str
    origin: Origin
    status: LotStatus
    stage: FlowStage
    location_id: Id | None = None
    needs_steeping: bool | None = None  # None until maturity/fungus is assessed
    campaign: int | None = None  # the campaign the raw seed arrived in (None: opening stock)
    # Quality (SPEC.md#lot-quality); None for lots without a measured quality (opening stock)
    germination_pct: float | None = Field(default=None, ge=0, le=100)
    waste_share: float = Field(default=0.0, ge=0, le=1)  # impurities in the lot's mass
    # Materials put into it; booked as opex when it is sold, written off when it is stopped
    materials_eur: float = Field(default=0.0, ge=0)
    # Purchase price booked as raw material when the lot entered processing (or at the
    # end of its campaign if it never did); None: not bought in the game (opening stock)
    purchase_eur: float | None = Field(default=None, ge=0)
    stopped_after: FlowStage | None = None  # stopped below the sales minimum after this step
    progress: float = Field(default=0.0, ge=0, le=1)
    available_at: datetime | None = None
    test_history: list[TestResult] = []

    @model_validator(mode="before")
    @classmethod
    def _intake_defaults_to_raw(cls, data: Any) -> Any:
        """Lots saved before intake_raw_t existed arrived with their raw_t."""
        if isinstance(data, dict) and data.get("intake_raw_t") is None and "raw_t" in data:
            return {**data, "intake_raw_t": data["raw_t"]}
        return data

    @model_validator(mode="after")
    def _check_progress(self) -> Self:
        if self.progress > 0 and self.status is not LotStatus.PROCESSING:
            raise ValueError(f"lot {self.id!r} has progress but is not processing")
        if self.status is LotStatus.GERMINATION_HOLD and self.available_at is None:
            raise ValueError(f"lot {self.id!r} is on germination hold without available_at")
        return self
