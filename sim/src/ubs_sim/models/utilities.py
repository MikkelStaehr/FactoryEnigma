"""Utilities: heat, power, compressed air and dust extraction."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ubs_sim.calendar import delivery_round, ready_round
from ubs_sim.enums import UtilityKind
from ubs_sim.figure import Figure, NonNegativeFigure, PositiveFigure
from ubs_sim.models.common import Id, Round, SimModel, duplicates
from ubs_sim.rules import RULES

UTILITY_UNITS: dict[UtilityKind, str] = {
    UtilityKind.HEAT: "kW",
    UtilityKind.POWER: "kW",
    UtilityKind.COMPRESSED_AIR: "Nm3/h",
    UtilityKind.EXTRACTION: "m3/h",
}


def _default_commissioning() -> Figure:
    return RULES.commissioning_months


class UtilityUnit(SimModel):
    """A supply unit (boiler, transformer, compressor, extraction fan, ...).

    ``capacity`` is in the unit of its kind, see ``UTILITY_UNITS``.
    """

    id: Id
    kind: UtilityKind
    description: str
    capacity: PositiveFigure
    price_eur: PositiveFigure
    lead_time_months: NonNegativeFigure
    commissioning_months: NonNegativeFigure = Field(default_factory=_default_commissioning)
    useful_life_years: PositiveFigure
    maintenance_eur_per_year: NonNegativeFigure | None = None
    zone_id: Id | None = None
    ordered_round: Round | None = None

    def ready_round(self) -> int | None:
        """Utility units are installed on delivery, then commissioned."""
        if self.ordered_round is None:
            return None
        delivered = delivery_round(self.ordered_round, self.lead_time_months.value)
        return ready_round(delivered, self.commissioning_months.value)


class Utilities(SimModel):
    """Installed utility supply. Demand is computed from operational machines."""

    units: list[UtilityUnit] = []

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        dupes = duplicates([u.id for u in self.units])
        if dupes:
            raise ValueError(f"duplicate utility unit ids: {dupes}")
        return self

    def capacity(self, kind: UtilityKind, round_: int) -> float:
        """Installed capacity of a utility that is ready in the given round."""
        total = 0.0
        for unit in self.units:
            ready = unit.ready_round()
            if unit.kind is kind and ready is not None and ready <= round_:
                total += unit.capacity.value
        return total
