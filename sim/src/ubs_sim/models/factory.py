"""FactoryState: the complete factory twin, with cross-model validation and YAML I/O."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import Field, field_validator, model_validator

from ubs_sim.calendar import campaign_window, round_start_date
from ubs_sim.enums import (
    LOCKED_STAGES,
    CostCenter,
    FlowStage,
    I45Requirement,
    MachineCategory,
    MachineStatus,
    UtilityKind,
    ZoneKind,
)
from ubs_sim.figure import iter_provenance
from ubs_sim.models.common import Round, SimModel, duplicates
from ubs_sim.models.ledger import Ledger
from ubs_sim.models.lot import Lot
from ubs_sim.models.machine import Machine, MachineSpec
from ubs_sim.models.params import SimParams
from ubs_sim.models.process import GerminationHold, ProcessStep
from ubs_sim.models.site import Site
from ubs_sim.models.staff import StaffMember
from ubs_sim.models.storage import Buffer
from ubs_sim.models.utilities import Utilities
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, RULES, TOTAL_ROUNDS

_TOLERANCE = 1e-6


class IntakeCutoff(SimModel):
    """Team decision: stop starting new lots in cleaning N days before campaign end."""

    campaign: int = Field(ge=1, le=int(RULES.campaigns.value))
    days_before_end: int = Field(ge=0)


def campaign_days(start_date: date, campaign: int) -> int:
    """Length of a campaign window in calendar days."""
    first, last = campaign_window(campaign)
    start = round_start_date(start_date, first)
    end = round_start_date(start_date, last)
    next_month = date(end.year + (end.month == 12), end.month % 12 + 1, 1)
    return (next_month - start).days


class FactoryState(SimModel):
    """Everything the simulator and the agents know about the factory at one round.

    ``current_round`` is the round about to be played: decisions are made for it and
    its costs are not yet booked. ``game_over`` is set after round 38 is simulated.
    """

    schema_version: Literal[1] = 1
    scenario: str
    description: str = ""
    start_date: date  # calendar date of round 1; must be 1 January
    current_round: Round = 1
    game_over: bool = False

    site: Site
    process_steps: list[ProcessStep]
    germination_holds: list[GerminationHold] = []
    machine_catalog: list[MachineSpec] = []
    machines: list[Machine] = []
    buffers: list[Buffer] = []
    utilities: Utilities = Field(default_factory=Utilities)
    lots: list[Lot] = []
    staff: list[StaffMember] = []
    ledger: Ledger
    intake_cutoffs: list[IntakeCutoff] = []
    sim_params: SimParams
    # Each played round's bottleneck (rounds without one are left out): Industry 4.5
    # requirement 5 in a round where nothing runs (SPEC.md#industry-45-evaluation)
    bottleneck_by_round: dict[Round, FlowStage] = {}

    @field_validator("start_date")
    @classmethod
    def _starts_in_january(cls, v: date) -> date:
        if (v.month, v.day) != (1, 1):
            raise ValueError("start_date must be 1 January (round 1 is January of year 1)")
        return v

    # ------------------------------------------------------------------ validation

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        problems = [
            *self._check_ids(),
            *self._check_process_steps(),
            *self._check_machines(),
            *self._check_legacy(),
            *self._check_buffers(),
            *self._check_lots(),
            *self._check_staff(),
            *self._check_utilities(),
            *self._check_budget(),
            *self._check_ledger_rounds(),
            *self._check_intake_cutoffs(),
        ]
        if problems:
            raise ValueError("invalid factory state:\n- " + "\n- ".join(problems))
        return self

    def _check_ids(self) -> list[str]:
        problems: list[str] = []
        line_ids = [line.id for step in self.process_steps for line in step.lines]
        buffer_ids = [b.id for b in self.buffers]
        for kind, ids in (
            ("machine spec", [s.id for s in self.machine_catalog]),
            ("machine", [m.id for m in self.machines]),
            ("line", line_ids),
            ("buffer", buffer_ids),
            ("lot", [lot.id for lot in self.lots]),
            ("staff", [s.id for s in self.staff]),
        ):
            problems += [f"duplicate {kind} id {d!r}" for d in duplicates(ids)]
        # Lots point at either a line or a buffer, so the two must not share ids.
        problems += [
            f"id {i!r} is used by both a line and a buffer"
            for i in sorted(set(line_ids) & set(buffer_ids))
        ]
        problems += [
            f"building {b.id!r} is ordered in the future"
            for b in self.site.buildings
            if b.ordered_round is not None and b.ordered_round > self.current_round
        ]
        return problems

    def _check_process_steps(self) -> list[str]:
        problems: list[str] = []
        stages = [s.stage.value for s in self.process_steps]
        problems += [f"process step {d!r} appears more than once" for d in duplicates(stages)]
        missing = sorted({s.value for s in LOCKED_STAGES} - set(stages))
        if missing:
            problems.append(f"missing process steps: {', '.join(missing)}")
        hold_stages = [h.after_stage.value for h in self.germination_holds]
        problems += [f"more than one germination hold after {d!r}" for d in duplicates(hold_stages)]
        return problems

    def _check_kit(
        self, kit: Machine, spec: MachineSpec, specs: dict[str, MachineSpec]
    ) -> list[str]:
        """A condition-monitoring kit monitors one process machine (SPEC.md#industry-45)."""
        target = next((m for m in self.machines if m.id == kit.monitors), None)
        if target is None:
            return [f"machine {kit.id!r} monitors unknown machine {kit.monitors!r}"]
        problems = []
        target_spec = specs.get(target.spec_id)
        if target.id == kit.id or (
            target_spec is not None and target_spec.category is not MachineCategory.PROCESS
        ):
            problems.append(f"machine {kit.id!r} can only monitor another process machine")
        if spec.category is MachineCategory.PROCESS:
            problems.append(f"process machine {kit.id!r} cannot be a condition-monitoring kit")
        if I45Requirement.PREDICTIVE_MAINTENANCE not in spec.industry45:
            problems.append(
                f"machine {kit.id!r} monitors {target.id!r}, but its spec does not list "
                "predictive_maintenance"
            )
        return problems

    def _check_machines(self) -> list[str]:
        problems: list[str] = []
        specs = self._specs()
        zones = {z.id: z for z in self.site.zones}
        line_stages = self._line_stages()
        for m in self.machines:
            spec = specs.get(m.spec_id)
            zone = zones.get(m.zone_id)
            if spec is None:
                problems.append(f"machine {m.id!r} references unknown spec {m.spec_id!r}")
            if zone is None:
                problems.append(f"machine {m.id!r} references unknown zone {m.zone_id!r}")
            if m.line_id is not None and m.line_id not in line_stages:
                problems.append(f"machine {m.id!r} references unknown line {m.line_id!r}")
            if m.ordered_round is not None and m.ordered_round > self.current_round:
                problems.append(f"machine {m.id!r} is ordered in the future")
            if spec is None:
                continue

            delivered = m.delivery_round(spec)
            if (
                m.install_start_round is not None
                and delivered is not None
                and m.install_start_round < delivered
            ):
                problems.append(
                    f"machine {m.id!r}: install_start_round {m.install_start_round} is before "
                    f"delivery in round {delivered}"
                )

            if spec.category is MachineCategory.PROCESS and m.line_id is None:
                problems.append(f"process machine {m.id!r} must be placed on a line")
            if m.monitors is not None:
                problems += self._check_kit(m, spec, specs)
            line_stage = line_stages.get(m.line_id) if m.line_id is not None else None
            if spec.stage is not None and line_stage is not None and spec.stage is not line_stage:
                problems.append(
                    f"machine {m.id!r} is built for {spec.stage.value} but sits on a "
                    f"{line_stage.value} line"
                )
            if zone is None:
                continue
            if spec.category is MachineCategory.LAB_INSTRUMENT and zone.kind is not (
                ZoneKind.ANALYSIS_LAB
            ):
                problems.append(f"lab instrument {m.id!r} must stand in an analysis_lab zone")
            if spec.atex_rating.severity < zone.atex_zone.severity:
                problems.append(
                    f"machine {m.id!r} is rated {spec.atex_rating.value} but zone "
                    f"{zone.id!r} is classified {zone.atex_zone.value}"
                )
            building = next((b for b in self.site.buildings if b.id == zone.building_id), None)
            if building is None:
                continue
            if spec.height_m.value > building.ceiling_height_m.value:
                problems.append(
                    f"machine {m.id!r} ({spec.height_m.value:g} m) is taller than the clear "
                    f"height of building {building.id!r} ({building.ceiling_height_m.value:g} m)"
                )
            installed = m.install_round(spec)
            built = building.ready_round()
            if installed is not None and (built is None or installed < built):
                when = "is not ordered" if built is None else f"is ready in round {built}"
                problems.append(
                    f"machine {m.id!r} is installed in round {installed}, but building "
                    f"{building.id!r} {when}"
                )
        return problems

    def _check_legacy(self) -> list[str]:
        """Legacy and new equipment on a step (SPEC.md#legacy-equipment).

        * New equipment may not produce before the legacy line's removal round.
        * In the legacy line's zone, installation may only start after the removal
          round (it may be delivered earlier and wait in storage); elsewhere it may be
          installed and commissioned in parallel.
        """
        problems: list[str] = []
        specs = self._specs()
        zone_ids = {z.id for z in self.site.zones}
        line_stages = self._line_stages()
        for step in self.process_steps:
            legacy = step.legacy
            if legacy is None:
                continue
            if legacy.zone_id not in zone_ids:
                problems.append(
                    f"legacy {step.stage.value} line references unknown zone {legacy.zone_id!r}"
                )
            if legacy.removal_round is None and self.current_round > LEGACY_REMOVAL_DEADLINE:
                problems.append(
                    f"legacy {step.stage.value} line has no removal_round after round "
                    f"{LEGACY_REMOVAL_DEADLINE}"
                )
            for m in self.machines:
                spec = specs.get(m.spec_id)
                if spec is None or m.line_id is None or line_stages.get(m.line_id) != step.stage:
                    continue
                installed = m.install_round(spec)
                ready = m.ready_round(spec)
                if installed is None or ready is None:
                    continue  # planned only
                removal = legacy.removal_round
                if removal is None:
                    problems.append(
                        f"machine {m.id!r} is ordered for {step.stage.value}, but the legacy "
                        f"line's removal_round is not scheduled"
                    )
                elif m.zone_id == legacy.zone_id and installed <= removal:
                    problems.append(
                        f"machine {m.id!r} is installed in round {installed} in zone "
                        f"{m.zone_id!r}, where legacy {step.stage.value} stands until it is "
                        f"removed in round {removal}; installation can start in round "
                        f"{removal + 1} at the earliest"
                    )
                elif ready < removal:
                    problems.append(
                        f"machine {m.id!r} is ready in round {ready}, but legacy "
                        f"{step.stage.value} runs until round {removal}"
                    )
        return problems

    def _check_buffers(self) -> list[str]:
        zone_ids = {z.id for z in self.site.zones}
        problems = [
            f"buffer {b.id!r} references unknown zone {b.zone_id!r}"
            for b in self.buffers
            if b.zone_id not in zone_ids
        ]
        problems += [
            f"buffer {b.id!r} is ordered in the future"
            for b in self.buffers
            if b.ordered_round is not None and b.ordered_round > self.current_round
        ]
        problems += [
            f"buffer {b.id!r}: from_stage {b.from_stage.value} must come before to_stage "
            f"{b.to_stage.value} in the flow"
            for b in self.buffers
            if b.from_stage is not None
            and b.to_stage is not None
            and self.flow_position(b.from_stage) >= self.flow_position(b.to_stage)
        ]
        return problems

    def _check_lots(self) -> list[str]:
        problems: list[str] = []
        line_stages = self._line_stages()
        buffer_ids = {b.id for b in self.buffers}
        for lot in self.lots:
            if lot.location_id is None:
                continue
            if lot.location_id in line_stages:
                if line_stages[lot.location_id] is not lot.stage:
                    problems.append(
                        f"lot {lot.id!r} is at {lot.stage.value} but sits on a "
                        f"{line_stages[lot.location_id].value} line"
                    )
            elif lot.location_id not in buffer_ids:
                problems.append(f"lot {lot.id!r} references unknown location {lot.location_id!r}")
        return problems

    def _check_staff(self) -> list[str]:
        return [
            f"staff {s.id!r} is hired in the future (round {s.hired_round})"
            for s in self.staff
            if s.hired_round > self.current_round
        ]

    def _check_utilities(self) -> list[str]:
        """Utility units must reference real zones and not be ordered in the future.

        Capacity versus demand is not validated: a machine without enough utility
        capacity waits (``waiting_for_utilities``) instead (SPEC.md#machines).
        """
        problems: list[str] = []
        zone_ids = {z.id for z in self.site.zones}
        for unit in self.utilities.units:
            if unit.zone_id is not None and unit.zone_id not in zone_ids:
                problems.append(
                    f"utility unit {unit.id!r} references unknown zone {unit.zone_id!r}"
                )
            if unit.ordered_round is not None and unit.ordered_round > self.current_round:
                problems.append(f"utility unit {unit.id!r} is ordered in the future")
        return problems

    def _check_budget(self) -> list[str]:
        budget = self.ledger.capex_budget.budget_eur.value
        committed = self.committed_capex_eur()
        if committed > budget + _TOLERANCE:
            return [
                f"committed capex {committed:,.0f} EUR exceeds the budget of {budget:,.0f} EUR "
                f"(incl. {self.committed_wages_eur():,.0f} EUR project wages to round "
                f"{TOTAL_ROUNDS})"
            ]
        return []

    def _check_ledger_rounds(self) -> list[str]:
        entries = [*self.ledger.capex_budget.entries, *self.ledger.opex]
        return [
            f"ledger entry {e.description!r} is posted in round {e.round}, after the current round"
            for e in entries
            if e.round > self.current_round
        ]

    def _check_intake_cutoffs(self) -> list[str]:
        problems = [
            f"more than one intake cutoff for campaign {d}"
            for d in duplicates([str(c.campaign) for c in self.intake_cutoffs])
        ]
        for c in self.intake_cutoffs:
            days = campaign_days(self.start_date, c.campaign)
            if c.days_before_end > days:
                problems.append(
                    f"intake cutoff for campaign {c.campaign} ({c.days_before_end} days) is "
                    f"longer than the campaign ({days} days)"
                )
        return problems

    # ------------------------------------------------------------------ queries

    def _specs(self) -> dict[str, MachineSpec]:
        return {s.id: s for s in self.machine_catalog}

    def _line_stages(self) -> dict[str, FlowStage]:
        return {line.id: step.stage for step in self.process_steps for line in step.lines}

    def step(self, stage: FlowStage) -> ProcessStep:
        for s in self.process_steps:
            if s.stage is stage:
                return s
        raise KeyError(stage)

    def flow_position(self, stage: FlowStage) -> float:
        """A stage's place in the flow; an added step stands just after the step it
        follows (SPEC.md#process-flow)."""
        step = next((s for s in self.process_steps if s.stage is stage), None)
        return step.position if step is not None else float(stage.order)

    def spec(self, spec_id: str) -> MachineSpec:
        return self._specs()[spec_id]

    def hold_after(self, stage: FlowStage) -> GerminationHold | None:
        return next((h for h in self.germination_holds if h.after_stage is stage), None)

    def zone_ready_round(self, zone_id: str) -> int | None:
        """First round a zone can be used: when its building is ready."""
        zone = self.site.zone(zone_id)
        return self.site.building(zone.building_id).ready_round()

    def buffer_ready_round(self, buffer: Buffer) -> int | None:
        built = self.zone_ready_round(buffer.zone_id)
        return None if built is None else max(buffer.ready_round(), built)

    def utility_unit_ready_round(self, unit_id: str) -> int | None:
        unit = next(u for u in self.utilities.units if u.id == unit_id)
        ready = unit.ready_round()
        if ready is None or unit.zone_id is None:
            return ready
        built = self.zone_ready_round(unit.zone_id)
        return None if built is None else max(ready, built)

    def intake_cutoff_days(self, campaign: int) -> int:
        """Days before campaign end after which cleaning starts no new lots."""
        for c in self.intake_cutoffs:
            if c.campaign == campaign:
                return c.days_before_end
        return int(self.sim_params.intake_cutoff_days.value)

    def machine_status(self, machine: Machine, round_: int | None = None) -> MachineStatus:
        r = self.current_round if round_ is None else round_
        spec = self.spec(machine.spec_id)
        delivered = machine.delivery_round(spec)
        installed = machine.install_round(spec)
        ready = machine.ready_round(spec)
        if delivered is None or installed is None or ready is None:
            return MachineStatus.PLANNED
        if r < delivered:
            return MachineStatus.ON_ORDER
        if r < installed:
            return MachineStatus.IN_STORAGE
        if r < ready:
            return MachineStatus.COMMISSIONING
        if self.utility_shortfalls(r).get(machine.id):
            return MachineStatus.WAITING_FOR_UTILITIES
        return MachineStatus.OPERATIONAL

    def utility_shortfalls(self, round_: int | None = None) -> dict[str, list[UtilityKind]]:
        """Commissioned machines and the utilities they cannot get in the round.

        Machines are supplied in the order they finished commissioning (then by id),
        each one only if every utility it needs still has capacity left. An empty
        list means the machine is supplied and operational.
        """
        r = self.current_round if round_ is None else round_
        specs = self._specs()
        free = {kind: self.utility_capacity(kind, r) for kind in UtilityKind}
        ready: list[tuple[int, str, MachineSpec]] = []
        for m in self.machines:
            spec = specs.get(m.spec_id)
            done = m.ready_round(spec) if spec is not None else None
            if spec is not None and done is not None and done <= r:
                ready.append((done, m.id, spec))
        shortfalls: dict[str, list[UtilityKind]] = {}
        for _, machine_id, spec in sorted(ready, key=lambda t: (t[0], t[1])):
            short = [k for k in UtilityKind if spec.utility_demand(k) > free[k] + _TOLERANCE]
            if not short:
                for kind in UtilityKind:
                    free[kind] -= spec.utility_demand(kind)
            shortfalls[machine_id] = short
        return shortfalls

    def utility_demand(self, kind: UtilityKind, round_: int | None = None) -> float:
        """Rated demand of all commissioned machines in the round (no diversity factor),
        whether or not they get the capacity."""
        r = self.current_round if round_ is None else round_
        specs = self._specs()
        total = 0.0
        for m in self.machines:
            spec = specs.get(m.spec_id)
            if spec is None:
                continue
            ready = m.ready_round(spec)
            if ready is not None and ready <= r:
                total += spec.utility_demand(kind)
        return total

    def utility_capacity(self, kind: UtilityKind, round_: int | None = None) -> float:
        """Capacity of utility units ready in the round (incl. their building)."""
        r = self.current_round if round_ is None else round_
        total = 0.0
        zone_ids = {z.id for z in self.site.zones}
        for unit in self.utilities.units:
            if unit.kind is not kind or (unit.zone_id is not None and unit.zone_id not in zone_ids):
                continue
            ready = self.utility_unit_ready_round(unit.id)
            if ready is not None and ready <= r:
                total += unit.capacity.value
        return total

    def utility_balance(self, round_: int | None = None) -> dict[UtilityKind, tuple[float, float]]:
        """``{kind: (installed capacity, demand)}`` for the round."""
        r = self.current_round if round_ is None else round_
        return {
            kind: (self.utility_capacity(kind, r), self.utility_demand(kind, r))
            for kind in UtilityKind
        }

    def committed_wages_eur(self) -> float:
        """Project wages of current staff from the current round to the end of the game.

        Hiring commits wages to the budget (SPEC.md#greenfield-and-budget).
        """
        if self.game_over:
            return 0.0
        return sum(
            s.monthly_cost_eur(r)
            for s in self.staff
            if s.cost_center is CostCenter.PROJECT
            for r in range(self.current_round, TOTAL_ROUNDS + 1)
        )

    def committed_capex_eur(self) -> float:
        """Booked capex + ordered but unbooked assets + committed project wages."""
        booked_refs = {e.ref_id for e in self.ledger.capex_budget.entries if e.ref_id is not None}
        specs = self._specs()
        unbooked = sum(
            specs[m.spec_id].price_eur.value
            for m in self.machines
            if m.ordered_round is not None and m.id not in booked_refs and m.spec_id in specs
        )
        unbooked += sum(
            u.price_eur.value
            for u in self.utilities.units
            if u.ordered_round is not None and u.id not in booked_refs
        )
        for asset in (*self.site.buildings, *self.buffers):
            if (
                asset.ordered_round is not None
                and asset.price_eur is not None
                and asset.id not in booked_refs
            ):
                unbooked += asset.price_eur.value
        return self.ledger.capex_budget.spent_eur + unbooked + self.committed_wages_eur()

    def staff_cost_eur(self, round_: int, cost_center: CostCenter | None = None) -> float:
        return sum(
            s.monthly_cost_eur(round_)
            for s in self.staff
            if cost_center is None or s.cost_center is cost_center
        )

    def open_estimates(self) -> list[str]:
        """Paths of every estimate still marked TODO."""
        return [path for path, p in iter_provenance(self) if p.is_todo]

    # ------------------------------------------------------------------ YAML I/O

    def to_yaml(self) -> str:
        return yaml.safe_dump(
            self.model_dump(mode="json"), sort_keys=False, allow_unicode=True, width=100
        )

    @classmethod
    def from_yaml(cls, text: str) -> Self:
        return cls.model_validate(yaml.safe_load(text))

    @classmethod
    def load(cls, path: str | Path) -> Self:
        return cls.from_yaml(Path(path).read_text(encoding="utf-8"))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_yaml(), encoding="utf-8")
