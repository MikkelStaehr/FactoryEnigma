"""Economics of a round: energy, opex, project wages, depreciation, cost per unit.

See SPEC.md#economics. Opex and wages are posted to the state's ledger.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ubs_sim.engine.flow import MonthResult
from ubs_sim.engine.report import EconomicsReport
from ubs_sim.engine.shifts import crews
from ubs_sim.enums import (
    LOCKED_STAGES,
    CapexCategory,
    CostCenter,
    FlowStage,
    MachineStatus,
    OpexCategory,
    StaffRole,
    UtilityKind,
    WageClass,
)
from ubs_sim.models import CapexEntry, FactoryState, OpexEntry
from ubs_sim.rules import hourly_rate_eur, monthly_hours

_N_STEPS = len(LOCKED_STAGES)  # legacy per-ton figures are for the whole plant


@dataclass
class EnergyResult:
    electricity_kwh: float = 0.0
    heat_kwh: float = 0.0
    by_stage: dict[FlowStage, float] = field(default_factory=lambda: defaultdict(float))

    @property
    def total_kwh(self) -> float:
        return self.electricity_kwh + self.heat_kwh


def round_energy(state: FactoryState, month: MonthResult) -> EnergyResult:
    """Energy used in the round.

    * New lines: each operational machine on a running line uses its power and heat,
      plus compressed air and extraction converted to electricity, while the line is busy.
    * Off-line machines (lab, IT, ...) use their power all month.
    * Legacy: kWh per harvested raw ton, split evenly over the process steps.
    """
    p = state.sim_params
    result = EnergyResult()
    for stage, runners in month.lines.items():
        for runner in runners:
            if runner.legacy:
                kwh = p.legacy_energy_kwh_per_t.value / _N_STEPS * runner.raw_out
                result.electricity_kwh += kwh
                result.by_stage[stage] += kwh
                continue
            hours = runner.busy_h
            for _, spec in runner.machines:
                electricity = hours * (
                    spec.power_kw.value
                    + spec.utility_demand(UtilityKind.COMPRESSED_AIR)
                    * p.compressed_air_kwh_per_nm3.value
                    + spec.utility_demand(UtilityKind.EXTRACTION)
                    / 1000
                    * p.extraction_kwh_per_1000_m3.value
                )
                heat = hours * spec.utility_demand(UtilityKind.HEAT)
                result.electricity_kwh += electricity
                result.heat_kwh += heat
                result.by_stage[stage] += electricity + heat
    specs = {s.id: s for s in state.machine_catalog}
    for m in state.machines:
        if m.line_id is None and state.machine_status(m) is MachineStatus.OPERATIONAL:
            result.electricity_kwh += specs[m.spec_id].power_kw.value * month.hours
    return result


def _operations_staff_eur(state: FactoryState, month: MonthResult) -> float:
    """Shift crews on running steps plus hired operations roles."""
    r = state.current_round
    p = state.sim_params
    per_operator = hourly_rate_eur(WageClass.BLUE_COLLAR) * monthly_hours()
    total = 0.0
    for step in state.process_steps:
        n_crews = crews(step.stage, r, p)
        equipment = month.equipment[step.stage]
        if n_crews == 0 or equipment == "none":
            continue
        if equipment == "legacy" and step.legacy is not None:
            per_shift = step.legacy.operators_per_shift.value
        else:
            runners = month.lines[step.stage]
            per_shift = sum(r_.operators for r_ in runners) + p.relief_operators_per_step.value
        total += per_shift * n_crews * per_operator
    return total + state.staff_cost_eur(r, CostCenter.OPERATIONS)


def _maintenance_eur(state: FactoryState, month: MonthResult) -> float:
    r = state.current_round
    specs = {s.id: s for s in state.machine_catalog}
    total = sum(
        specs[m.spec_id].maintenance_eur_per_year.value / 12
        for m in state.machines
        if state.machine_status(m) is MachineStatus.OPERATIONAL
    )
    for unit in state.utilities.units:
        ready = state.utility_unit_ready_round(unit.id)
        if unit.maintenance_eur_per_year is not None and ready is not None and ready <= r:
            total += unit.maintenance_eur_per_year.value / 12
    legacy_per_t = state.sim_params.legacy_maintenance_eur_per_t.value / _N_STEPS
    for runners in month.lines.values():
        total += sum(legacy_per_t * runner.raw_out for runner in runners if runner.legacy)
    return total


def _storage_eur(state: FactoryState, month: MonthResult) -> float:
    """Average stored tons x price; raw seed waiting at the raw intake (today's raw
    storage and the yard) is not ours to store, only a designed raw buffer is."""
    tons = sum(
        node.average(month.hours)
        for node in month.nodes
        if node.designed or node.upstream is not FlowStage.RAW_RECEIPT
    )
    return tons * state.sim_params.storage_eur_per_t_month.value


def book_round(
    state: FactoryState,
    month: MonthResult,
    energy: EnergyResult,
    written_off_eur: float = 0.0,
    raw_material_eur: float = 0.0,
) -> EconomicsReport:
    """Post the round's opex and project wages to the ledger and summarise the economics.

    ``raw_material_eur`` is the raw seed bought this round: the lots that entered
    processing, and at the end of a campaign the seed that never did, at their genetic
    line's price. ``written_off_eur`` is the materials in lots lost this round (stopped
    below the sales minimum). Lost raw seed is not written off: it was booked when it was
    bought, and the loss shows as fewer units. The materials of the lots sold are booked
    as their own category, so each lot's materials are booked once.
    """
    r = state.current_round
    p = state.sim_params
    opex = {
        OpexCategory.OPERATIONS_STAFF: _operations_staff_eur(state, month),
        OpexCategory.ENERGY: energy.electricity_kwh * p.electricity_eur_per_kwh.value
        + energy.heat_kwh * p.heat_eur_per_kwh.value,
        OpexCategory.MAINTENANCE: _maintenance_eur(state, month),
        OpexCategory.STORAGE: _storage_eur(state, month),
        OpexCategory.RAW_MATERIAL: raw_material_eur,
        OpexCategory.MATERIALS: month.sold_materials_eur,
        OpexCategory.WRITE_OFF: written_off_eur,
    }
    opex = {k: round(v, 2) for k, v in opex.items()}
    for category, amount in opex.items():
        if amount > 0:
            state.ledger.opex.append(
                OpexEntry(round=r, category=category, amount_eur=amount, description=category.value)
            )

    project = [s for s in state.staff if s.cost_center is CostCenter.PROJECT]
    wages = {
        CapexCategory.PROJECT_STAFF: sum(
            s.monthly_cost_eur(r) for s in project if s.role is not StaffRole.CONSULTANT
        ),
        CapexCategory.CONSULTANTS: sum(
            s.monthly_cost_eur(r) for s in project if s.role is StaffRole.CONSULTANT
        ),
    }
    for category, amount in wages.items():
        if amount > 0:
            state.ledger.capex_budget.entries.append(
                CapexEntry(
                    round=r,
                    category=category,
                    amount_eur=round(amount, 2),
                    description=f"{category.value} wages",
                )
            )

    capex_by_category: dict[CapexCategory, float] = defaultdict(float)
    for entry in state.ledger.capex_budget.entries:
        if entry.round == r:
            capex_by_category[entry.category] += entry.amount_eur
    depreciation = state.ledger.depreciation_eur(r)
    opex_total = sum(opex.values())
    units = month.sold_t * p.units_per_t
    budget = state.ledger.capex_budget
    return EconomicsReport(
        opex_eur=opex_total,
        opex_by_category=opex,
        capex_eur=sum(capex_by_category.values()),
        capex_by_category=dict(capex_by_category),
        depreciation_eur=depreciation,
        capex_spent_eur=budget.spent_eur,
        capex_budget_remaining_eur=budget.remaining_eur,
        committed_capex_eur=0.0,  # filled in by the runner on the final state
        tons_sold=month.sold_t,
        units_sold=units,
        cost_per_unit_eur=(opex_total + depreciation) / units if units > 0 else None,
    )
