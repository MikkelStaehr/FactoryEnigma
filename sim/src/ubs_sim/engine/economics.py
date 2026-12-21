"""Economics of a round: energy, opex, project wages, depreciation, cost per unit.

See SPEC.md#economics. Opex and wages are posted to the state's ledger.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ubs_sim.engine.flow import MonthResult
from ubs_sim.engine.report import EconomicsReport, I45EffectReport
from ubs_sim.engine.shifts import crews
from ubs_sim.enums import (
    LOCKED_STAGES,
    CapexCategory,
    CostCenter,
    FlowStage,
    I45Requirement,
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
    # Saved by metering energy per step (SPEC.md#industry-45-effects)
    saved_electricity_kwh: float = 0.0
    saved_heat_kwh: float = 0.0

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
            metered = month.coverage.covers(stage, I45Requirement.ENERGY_PER_TON)
            keep = 1 - p.industry45_effects.energy_cut.value if metered else 1.0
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
                result.saved_electricity_kwh += electricity * (1 - keep)
                result.saved_heat_kwh += heat * (1 - keep)
                electricity, heat = electricity * keep, heat * keep
                result.electricity_kwh += electricity
                result.heat_kwh += heat
                result.by_stage[stage] += electricity + heat
    specs = {s.id: s for s in state.machine_catalog}
    for m in state.machines:
        if m.line_id is None and state.machine_status(m) is MachineStatus.OPERATIONAL:
            result.electricity_kwh += specs[m.spec_id].power_kw.value * month.hours
    return result


_STAFF_CUTS = {
    I45Requirement.NO_MANUAL_ENTRY: "no_manual_entry_staff_cut",
    I45Requirement.LOT_TRACEABILITY: "lot_traceability_staff_cut",
}


def _operations_staff_eur(state: FactoryState, month: MonthResult) -> float:
    return _operations_staff(state, month)[0]


def _operations_staff(
    state: FactoryState, month: MonthResult
) -> tuple[float, dict[I45Requirement, float]]:
    """Shift crews on running steps plus hired operations roles, and what Industry 4.5
    saved of the crews' cost: a step covered by no manual entry or lot traceability
    needs less operator time (SPEC.md#industry-45-effects)."""
    r = state.current_round
    p = state.sim_params
    fx = p.industry45_effects
    per_operator = hourly_rate_eur(WageClass.BLUE_COLLAR) * monthly_hours()
    total = 0.0
    saved: dict[I45Requirement, float] = defaultdict(float)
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
        cost = per_shift * n_crews * per_operator
        for requirement, name in _STAFF_CUTS.items():
            if equipment == "new" and month.coverage.covers(step.stage, requirement):
                cut = cost * getattr(fx, name).value
                saved[requirement] += cut
                total -= cut
        total += cost
    return total + state.staff_cost_eur(r, CostCenter.OPERATIONS), dict(saved)


def _maintenance_eur(state: FactoryState, month: MonthResult) -> float:
    return _maintenance(state, month)[0]


def _maintenance(state: FactoryState, month: MonthResult) -> tuple[float, float]:
    """Maintenance of operational machines and ready utility units, and what predictive
    maintenance saved on the machines it covers (SPEC.md#industry-45-effects)."""
    r = state.current_round
    specs = {s.id: s for s in state.machine_catalog}
    cut = state.sim_params.industry45_effects.predictive_maintenance_cut.value
    total = saved = 0.0
    for m in state.machines:
        if state.machine_status(m) is not MachineStatus.OPERATIONAL:
            continue
        monthly = specs[m.spec_id].maintenance_eur_per_year.value / 12
        if m.id in month.coverage.monitored:
            saved += monthly * cut
            monthly *= 1 - cut
        total += monthly
    for unit in state.utilities.units:
        ready = state.utility_unit_ready_round(unit.id)
        if unit.maintenance_eur_per_year is not None and ready is not None and ready <= r:
            total += unit.maintenance_eur_per_year.value / 12
    legacy_per_t = state.sim_params.legacy_maintenance_eur_per_t.value / _N_STEPS
    for runners in month.lines.values():
        total += sum(legacy_per_t * runner.raw_out for runner in runners if runner.legacy)
    return total, saved


def i45_effects(
    state: FactoryState, month: MonthResult, energy: EnergyResult
) -> list[I45EffectReport]:
    """The Industry 4.5 effects applied in the round, where, and what they saved
    (SPEC.md#industry-45-effects)."""
    p = state.sim_params
    fx = p.industry45_effects
    cov = month.coverage
    _, staff_saved = _operations_staff(state, month)
    _, maintenance_saved = _maintenance(state, month)
    effects: list[I45EffectReport] = []

    def steps_with(requirement: I45Requirement) -> list[str]:
        return [
            s.value for s in sorted(cov.steps, key=lambda s: s.order) if cov.covers(s, requirement)
        ]

    for requirement, name in _STAFF_CUTS.items():
        where = steps_with(requirement)
        if where:
            effects.append(
                I45EffectReport(
                    effect=requirement.value,
                    where=where,
                    detail=f"operator cost -{getattr(fx, name).value:.0%}",
                    saved_eur=round(staff_saved.get(requirement, 0.0), 2),
                )
            )
    where = steps_with(I45Requirement.INLINE_QUALITY)
    if where:
        kept_t = sum(t for t, _ in month.seed_kept.values())
        kept_eur = sum(eur for _, eur in month.seed_kept.values())
        effects.append(
            I45EffectReport(
                effect=I45Requirement.INLINE_QUALITY.value,
                where=where,
                detail=f"process loss -{fx.inline_quality_loss_cut.value:.0%}: {kept_t:,.1f} t "
                f"good seed kept (raw price {kept_eur:,.0f} EUR)",
            )
        )
    if cov.monitored:
        effects.append(
            I45EffectReport(
                effect=I45Requirement.PREDICTIVE_MAINTENANCE.value,
                where=sorted(cov.monitored),
                detail=f"MTBF x{fx.predictive_mtbf_factor.value:g}, MTTR "
                f"x{fx.predictive_mttr_factor.value:g}, maintenance "
                f"-{fx.predictive_maintenance_cut.value:.0%}",
                saved_eur=round(maintenance_saved, 2),
            )
        )
    if cov.erp:
        new = [s.value for s, eq in month.equipment.items() if eq == "new"]
        if new:
            effects.append(
                I45EffectReport(
                    effect=I45Requirement.ERP_TO_LINE.value,
                    where=sorted(new, key=lambda v: FlowStage(v).order),
                    detail=f"changeovers and cleanouts -{fx.erp_changeover_cut.value:.0%}",
                )
            )
    where = steps_with(I45Requirement.ENERGY_PER_TON)
    if where:
        saved = (
            energy.saved_electricity_kwh * p.electricity_eur_per_kwh.value
            + energy.saved_heat_kwh * p.heat_eur_per_kwh.value
        )
        effects.append(
            I45EffectReport(
                effect=I45Requirement.ENERGY_PER_TON.value,
                where=where,
                detail=f"energy -{fx.energy_cut.value:.0%}",
                saved_eur=round(saved, 2),
            )
        )
    if cov.rapid_steps:
        released = sum(month.early_releases.values())
        effects.append(
            I45EffectReport(
                effect="rapid_tests",
                where=[s.value for s in sorted(cov.rapid_steps, key=lambda s: s.order)],
                detail=f"germination hold -{fx.rapid_test_hold_cut_days.value:g} days: "
                f"{released} lot(s) released early",
            )
        )
    return effects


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
