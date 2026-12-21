"""Machines: catalog specs and installed units."""

from __future__ import annotations

from datetime import datetime
from typing import Self

from pydantic import Field, model_validator

from ubs_sim.calendar import delivery_round, ready_round
from ubs_sim.enums import AtexZone, FlowStage, I45Requirement, MachineCategory, UtilityKind
from ubs_sim.figure import (
    Figure,
    FractionFigure,
    NonNegativeFigure,
    PositiveFigure,
    ShareFigure,
)
from ubs_sim.models.common import Id, Round, SimModel, duplicates
from ubs_sim.rules import RULES


def _default_commissioning() -> Figure:
    return RULES.commissioning_months


class OEEAssumption(SimModel):
    availability: FractionFigure
    performance: FractionFigure
    quality: FractionFigure

    @property
    def oee(self) -> float:
        return self.availability.value * self.performance.value * self.quality.value


class MachineSpec(SimModel):
    """A machine model as offered by a manufacturer (catalog entry).

    Utility demands left as ``None`` mean the machine does not use that utility.
    """

    id: Id
    model: str
    manufacturer: str
    category: MachineCategory
    stage: FlowStage | None = None  # the process step the machine is built for

    capacity_t_per_h: PositiveFigure | None = None
    power_kw: NonNegativeFigure
    heat_kw: NonNegativeFigure | None = None
    compressed_air_nm3_per_h: NonNegativeFigure | None = None
    extraction_m3_per_h: NonNegativeFigure | None = None
    atex_rating: AtexZone = AtexZone.NONE  # most severe zone it may be placed in

    width_m: PositiveFigure
    depth_m: PositiveFigure
    height_m: PositiveFigure

    price_eur: PositiveFigure
    lead_time_months: NonNegativeFigure
    commissioning_months: NonNegativeFigure = Field(default_factory=_default_commissioning)
    maintenance_eur_per_year: NonNegativeFigure
    useful_life_years: PositiveFigure
    oee: OEEAssumption | None = None

    # What the machine does to the lot (SPEC.md#lot-quality). None: no figure, so the
    # step's default applies (its mass yield and waste removal; no rejects, no effect).
    mass_yield: PositiveFigure | None = None  # output t / input t
    seed_reject_share: ShareFigure | None = None  # share of the seed sorted out (lost raw)
    waste_removal_share: ShareFigure | None = None  # share of the lot's waste removed
    germination_effect_pts: Figure | None = None  # change in germination, % points

    mtbf_h: PositiveFigure | None = None  # None: the step's default_mtbf_h_by_stage
    mttr_h: PositiveFigure | None = None  # None: SimParams.default_mttr_h

    critical: bool = False  # counts towards Industry 4.5 requirement 1
    industry45: list[I45Requirement] = []
    # Lab instruments: the tested steps whose samples they screen fast, which shortens
    # those steps' germination holds (SPEC.md#industry-45-effects)
    rapid_test_steps: list[FlowStage] = []

    @model_validator(mode="after")
    def _check_spec(self) -> Self:
        if self.category is MachineCategory.PROCESS:
            if self.stage is None:
                raise ValueError(f"process machine {self.id!r} must name its stage")
            if self.capacity_t_per_h is None:
                raise ValueError(f"process machine {self.id!r} must have capacity_t_per_h")
        if self.stage is not None and not self.stage.has_lines:
            raise ValueError(f"machine {self.id!r}: {self.stage.value} has no machine lines")
        effect = self.germination_effect_pts
        if effect is not None and not -100 <= effect.value <= 100:
            raise ValueError(f"machine {self.id!r}: germination_effect_pts must be in [-100, 100]")
        dupes = duplicates([r.value for r in self.industry45])
        if dupes:
            raise ValueError(f"machine {self.id!r}: duplicate industry45 entries {dupes}")
        if self.rapid_test_steps and self.category is not MachineCategory.LAB_INSTRUMENT:
            raise ValueError(f"machine {self.id!r}: only lab instruments have rapid_test_steps")
        return self

    @property
    def footprint_m2(self) -> float:
        return self.width_m.value * self.depth_m.value

    def utility_demand(self, kind: UtilityKind) -> float:
        figure = {
            UtilityKind.POWER: self.power_kw,
            UtilityKind.HEAT: self.heat_kw,
            UtilityKind.COMPRESSED_AIR: self.compressed_air_nm3_per_h,
            UtilityKind.EXTRACTION: self.extraction_m3_per_h,
        }[kind]
        return figure.value if figure is not None else 0.0


class Machine(SimModel):
    """An installed (or planned) unit of a catalog spec.

    Timeline (SPEC.md#machines):

    * ``ordered_round`` - None while the machine is only planned.
    * delivery - ordered round + lead time + ``delay_rounds`` (random delivery delays).
    * ``install_start_round`` - None means installation starts on delivery. If set
      later, the machine waits in storage between delivery and installation.
    * operational - installation start + commissioning.
    """

    id: Id
    spec_id: Id
    zone_id: Id
    line_id: Id | None = None  # None for lab instruments and other off-line equipment
    ordered_round: Round | None = None
    install_start_round: Round | None = None
    delay_rounds: int = Field(default=0, ge=0)
    down_until: datetime | None = None  # repair in progress (simulation state)
    # A condition-monitoring kit: the process machine it monitors (SPEC.md#industry-45)
    monitors: Id | None = None

    @model_validator(mode="after")
    def _install_needs_order(self) -> Self:
        if self.install_start_round is not None and self.ordered_round is None:
            raise ValueError(f"machine {self.id!r}: install_start_round requires ordered_round")
        return self

    def delivery_round(self, spec: MachineSpec) -> int | None:
        if self.ordered_round is None:
            return None
        return delivery_round(self.ordered_round, spec.lead_time_months.value) + self.delay_rounds

    def install_round(self, spec: MachineSpec) -> int | None:
        """Round installation starts: ``install_start_round``, or the delivery round."""
        delivered = self.delivery_round(spec)
        if delivered is None:
            return None
        return delivered if self.install_start_round is None else self.install_start_round

    def ready_round(self, spec: MachineSpec) -> int | None:
        install = self.install_round(spec)
        if install is None:
            return None
        return ready_round(install, spec.commissioning_months.value)
