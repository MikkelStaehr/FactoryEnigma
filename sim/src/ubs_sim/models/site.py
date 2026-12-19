"""Site: plot, buildings with gates, and zones."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from ubs_sim.calendar import months_to_rounds
from ubs_sim.enums import AtexZone, GateKind, ZoneKind
from ubs_sim.figure import NonNegativeFigure, PositiveFigure
from ubs_sim.models.common import Id, Round, SimModel, duplicates

_AREA_TOLERANCE_M2 = 1e-6


class Plot(SimModel):
    """The land the factory stands on. Modelled as a rectangle."""

    width_m: PositiveFigure
    depth_m: PositiveFigure

    @property
    def area_m2(self) -> float:
        return self.width_m.value * self.depth_m.value


class Gate(SimModel):
    id: Id
    kind: GateKind
    width_m: PositiveFigure
    height_m: PositiveFigure


class Building(SimModel):
    """A building on the plot. New builds have a price and a construction time."""

    id: Id
    name: str
    existing: bool  # True for the existing building; False for new builds
    width_m: PositiveFigure
    depth_m: PositiveFigure
    ceiling_height_m: PositiveFigure  # clear height available for equipment
    gates: list[Gate] = []
    price_eur: PositiveFigure | None = None
    construction_months: NonNegativeFigure | None = None
    useful_life_years: PositiveFigure | None = None
    ordered_round: Round | None = None  # None: planned (new) or existing

    @model_validator(mode="after")
    def _check_construction(self) -> Self:
        new_fields = (self.price_eur, self.construction_months, self.ordered_round)
        if self.existing and any(f is not None for f in new_fields):
            raise ValueError(f"existing building {self.id!r} has no construction data")
        if not self.existing and self.construction_months is None:
            raise ValueError(f"new building {self.id!r} needs construction_months")
        return self

    @property
    def footprint_m2(self) -> float:
        return self.width_m.value * self.depth_m.value

    def ready_round(self) -> int | None:
        """First round the building can be used; None while a new build is not ordered."""
        if self.existing:
            return 1
        if self.ordered_round is None or self.construction_months is None:
            return None
        return self.ordered_round + months_to_rounds(self.construction_months.value)


class Zone(SimModel):
    """A functional area inside a building (production, warehouse, analysis lab, ...)."""

    id: Id
    name: str
    kind: ZoneKind
    building_id: Id
    area_m2: PositiveFigure
    atex_zone: AtexZone = AtexZone.NONE


class Site(SimModel):
    plot: Plot
    buildings: list[Building]
    zones: list[Zone] = []

    @model_validator(mode="after")
    def _check_layout(self) -> Self:
        problems: list[str] = []
        for kind, ids in (
            ("building", [b.id for b in self.buildings]),
            ("zone", [z.id for z in self.zones]),
            ("gate", [g.id for b in self.buildings for g in b.gates]),
        ):
            problems += [f"duplicate {kind} id {d!r}" for d in duplicates(ids)]

        footprint = sum(b.footprint_m2 for b in self.buildings)
        if footprint > self.plot.area_m2 + _AREA_TOLERANCE_M2:
            problems.append(
                f"building footprints ({footprint:.0f} m2) exceed plot area "
                f"({self.plot.area_m2:.0f} m2)"
            )

        buildings = {b.id: b for b in self.buildings}
        zone_area: dict[str, float] = {}
        for zone in self.zones:
            if zone.building_id not in buildings:
                problems.append(
                    f"zone {zone.id!r} references unknown building {zone.building_id!r}"
                )
                continue
            zone_area[zone.building_id] = zone_area.get(zone.building_id, 0.0) + zone.area_m2.value
        for building_id, area in zone_area.items():
            footprint_b = buildings[building_id].footprint_m2
            if area > footprint_b + _AREA_TOLERANCE_M2:
                problems.append(
                    f"zones in building {building_id!r} ({area:.0f} m2) exceed its footprint "
                    f"({footprint_b:.0f} m2)"
                )

        if problems:
            raise ValueError("; ".join(problems))
        return self

    def building(self, building_id: str) -> Building:
        for b in self.buildings:
            if b.id == building_id:
                return b
        raise KeyError(building_id)

    def zone(self, zone_id: str) -> Zone:
        for z in self.zones:
            if z.id == zone_id:
                return z
        raise KeyError(zone_id)
