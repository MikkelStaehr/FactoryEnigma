"""Process steps, lines, legacy equipment and germination holds."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ubs_sim.enums import ADDABLE_PLACES, ADDABLE_STAGES, OPTIONAL_STAGES, FlowStage
from ubs_sim.figure import (
    NonNegativeFigure,
    PositiveFigure,
    Provenance,
    iter_provenance,
)
from ubs_sim.models.common import Id, Round, SimModel, duplicates
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, MAX_LINES_PER_STEP


class SeedSpec(SimModel):
    """Bounds on the material entering or leaving a step, e.g. the seed size spectrum."""

    min_size_mm: PositiveFigure | None = None
    max_size_mm: PositiveFigure | None = None
    max_moisture_pct: NonNegativeFigure | None = None
    min_germination_pct: NonNegativeFigure | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if (
            self.min_size_mm is not None
            and self.max_size_mm is not None
            and self.min_size_mm.value >= self.max_size_mm.value
        ):
            raise ValueError("min_size_mm must be smaller than max_size_mm")
        for name in ("max_moisture_pct", "min_germination_pct"):
            pct = getattr(self, name)
            if pct is not None and pct.value > 100:
                raise ValueError(f"{name} must be <= 100")
        return self


class Line(SimModel):
    """One of at most two parallel lines in a process step. Machines point to it."""

    id: Id
    name: str | None = None
    operators_per_shift: NonNegativeFigure | None = None  # None: SimParams default


class LegacyLine(SimModel):
    """Today's equipment for one process step, run as a black box (SPEC.md#legacy-equipment).

    It produces in rounds before ``removal_round`` and is removed during that round.
    ``None`` means removal is not scheduled yet. ``zone_id`` is where it stands: new
    machines in the same zone can only be installed after the removal round.
    All numbers must be estimates.
    """

    zone_id: Id
    capacity_t_per_campaign: PositiveFigure
    operators_per_shift: NonNegativeFigure
    removal_round: Round | None = None

    @model_validator(mode="after")
    def _check_legacy(self) -> Self:
        sourced = [path for path, p in iter_provenance(self) if not p.is_estimate]
        if sourced:
            raise ValueError(f"legacy equipment numbers must be estimates: {', '.join(sourced)}")
        if self.removal_round is not None and self.removal_round > LEGACY_REMOVAL_DEADLINE:
            raise ValueError(
                f"legacy lines must be removed by round {LEGACY_REMOVAL_DEADLINE} (July, year 2): "
                f"greenfield replaces all equipment; got removal_round {self.removal_round}"
            )
        return self

    def operational_in(self, round_: int) -> bool:
        return self.removal_round is None or round_ < self.removal_round


class ProcessStep(SimModel):
    """A process step in the flow, with up to two machine lines."""

    stage: FlowStage
    # An added step's place: the step it follows (SPEC.md#process-flow). None for the
    # locked steps; an added step without one gets its default place.
    after: FlowStage | None = None
    lines: list[Line] = []
    input_spec: SeedSpec | None = None
    output_spec: SeedSpec | None = None
    legacy: LegacyLine | None = None

    @model_validator(mode="after")
    def _check_step(self) -> Self:
        if not self.stage.has_lines:
            raise ValueError(f"{self.stage.value} is a buffer/storage stage, not a process step")
        if self.stage in ADDABLE_STAGES:
            places = ADDABLE_PLACES[self.stage]
            if self.after is None:
                self.after = places[0]
            elif self.after not in places:
                allowed = ", ".join(s.value for s in places)
                raise ValueError(
                    f"{self.stage.value} can stand after {allowed}, not after {self.after.value}"
                )
        elif self.after is not None:
            raise ValueError(f"{self.stage.value} is a locked step: its place is fixed")
        if len(self.lines) > MAX_LINES_PER_STEP:
            raise ValueError(
                f"{self.stage.value} has {len(self.lines)} lines; "
                f"at most {MAX_LINES_PER_STEP} lines per process step are allowed"
            )
        dupes = duplicates([line.id for line in self.lines])
        if dupes:
            raise ValueError(f"duplicate line ids in {self.stage.value}: {dupes}")
        return self

    @property
    def position(self) -> float:
        """Its place in the flow: an added step stands just after the step it follows."""
        return self.after.order + 0.5 if self.after is not None else float(self.stage.order)

    @property
    def optional(self) -> bool:
        """Steeping is only applied to lots that need it."""
        return self.stage in OPTIONAL_STAGES


class GerminationTest(SimModel):
    name: str
    duration_days: PositiveFigure


class GerminationHold(SimModel):
    """Germination tests a lot must pass after a step before it may continue."""

    after_stage: FlowStage
    tests: list[GerminationTest] = Field(min_length=1)
    parallel: bool = True
    basis: Provenance  # why these tests apply at this transition and how they run
    # How long the lot is held. Starts at the test duration; investments such as faster
    # tests or germination prediction may reduce it later (SPEC.md#germination-tests).
    hold_days: PositiveFigure

    @model_validator(mode="after")
    def _check_hold(self) -> Self:
        if not self.after_stage.has_lines:
            raise ValueError(
                f"germination holds follow process steps, not {self.after_stage.value}"
            )
        dupes = duplicates([t.name for t in self.tests])
        if dupes:
            raise ValueError(f"duplicate test names after {self.after_stage.value}: {dupes}")
        return self

    @property
    def test_days(self) -> float:
        """Duration of the tests themselves (longest if parallel, else the sum)."""
        durations = [t.duration_days.value for t in self.tests]
        return max(durations) if self.parallel else sum(durations)
