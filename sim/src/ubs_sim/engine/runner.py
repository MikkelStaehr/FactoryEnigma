"""simulate_round, multi-round runs and Monte Carlo (SPEC.md#simulation)."""

from __future__ import annotations

import random
import statistics
from typing import Any

from ubs_sim.calendar import campaign_window, year_month
from ubs_sim.engine.decisions import apply_decisions
from ubs_sim.engine.economics import book_round, round_energy
from ubs_sim.engine.flow import MonthResult, MonthSim
from ubs_sim.engine.i45 import evaluate
from ubs_sim.engine.report import (
    BufferReport,
    CampaignResult,
    CampaignStats,
    MonteCarloSummary,
    RoundReport,
    SimEvent,
    Stat,
    StepReport,
)
from ubs_sim.enums import LINE_STAGES, FlowStage, LotStatus
from ubs_sim.models import FactoryState
from ubs_sim.rules import RULES, TOTAL_ROUNDS

Plan = dict[int, list[Any]]  # round -> decisions


def _delivery_delays(state: FactoryState, seed: int) -> list[SimEvent]:
    """Random delays for machine deliveries due this round."""
    r = state.current_round
    p = state.sim_params
    rng = random.Random(f"{seed}:{r}:delays")
    specs = {s.id: s for s in state.machine_catalog}
    events: list[SimEvent] = []
    for m in state.machines:
        if m.ordered_round is None or m.delivery_round(specs[m.spec_id]) != r:
            continue
        if rng.random() >= p.delivery_delay_probability.value:
            continue
        months = rng.randint(1, max(1, int(p.delivery_delay_max_months.value)))
        m.delay_rounds += months
        new = m.delivery_round(specs[m.spec_id])
        events.append(
            SimEvent(
                kind="delivery_delay",
                subject=m.id,
                detail=f"delivery moved from round {r} to round {new}",
            )
        )
        if m.install_start_round is not None and m.install_start_round < new:
            m.install_start_round = new if new <= TOTAL_ROUNDS else None
            events.append(
                SimEvent(
                    kind="install_moved",
                    subject=m.id,
                    detail=f"installation moved to round {new} (delivery)",
                )
            )
    return events


def _asset_ready_round(state: FactoryState, ref_id: str) -> int | None:
    specs = {s.id: s for s in state.machine_catalog}
    for m in state.machines:
        if m.id == ref_id:
            return m.ready_round(specs[m.spec_id])
    for u in state.utilities.units:
        if u.id == ref_id:
            return state.utility_unit_ready_round(u.id)
    for b in state.site.buildings:
        if b.id == ref_id:
            return b.ready_round()
    for buf in state.buffers:
        if buf.id == ref_id:
            return state.buffer_ready_round(buf)
    return None


def _set_in_service(state: FactoryState) -> None:
    """Start depreciation of capex entries whose asset is ready this round."""
    r = state.current_round
    for entry in state.ledger.capex_budget.entries:
        if entry.in_service_round is not None or entry.useful_life_years is None:
            continue
        if entry.ref_id is None:
            continue
        ready = _asset_ready_round(state, entry.ref_id)
        if ready is not None and ready <= r:
            entry.in_service_round = max(ready, entry.round)


def _step_reports(month: MonthResult, energy_by_stage: dict[FlowStage, float]) -> list[StepReport]:
    reports = []
    for stage in sorted(LINE_STAGES, key=lambda s: s.order):
        runners = month.lines[stage]
        scheduled = sum(r.schedule.total for r in runners)
        busy = sum(r.busy_h for r in runners)
        tons_in = sum(r.tons_in for r in runners)
        kwh = energy_by_stage.get(stage, 0.0)
        reports.append(
            StepReport(
                stage=stage,
                equipment=month.equipment[stage],  # type: ignore[arg-type]
                lines_running=len(runners),
                scheduled_hours=scheduled,
                busy_hours=busy,
                blocked_hours=sum(r.blocked_h for r in runners),
                starved_hours=sum(r.starved_h for r in runners),
                down_hours=sum(r.down_h for r in runners),
                utilization=busy / scheduled if scheduled > 0 else 0.0,
                lots_processed=sum(r.lots_done for r in runners),
                tons_in=tons_in,
                tons_out=sum(r.tons_out for r in runners),
                raw_t_out=sum(r.raw_out for r in runners),
                energy_kwh=kwh,
                kwh_per_t=kwh / tons_in if tons_in > 0 else None,
            )
        )
    return reports


def _bottleneck(steps: list[StepReport]) -> FlowStage | None:
    """The step with the highest utilisation (busy / scheduled) in the round."""
    active = [s for s in steps if s.scheduled_hours > 0 and s.busy_hours > 0]
    if not active:
        return None
    return max(active, key=lambda s: (s.utilization, -s.stage.order)).stage


def _buffer_reports(month: MonthResult) -> list[BufferReport]:
    reports = []
    for node in month.nodes:
        if not node.designed and node.max_level <= 0 and not node.lots:
            continue
        reports.append(
            BufferReport(
                id=node.key,
                designed=node.designed,
                capacity_t=None if node.capacity_t == float("inf") else node.capacity_t,
                level_t=node.level,
                avg_level_t=node.average(month.hours),
                max_level_t=node.max_level,
                lots=len(node.lots),
            )
        )
    return reports


def simulate_round(
    state: FactoryState, decisions: list[Any] | None = None, seed: int = 0
) -> tuple[FactoryState, RoundReport]:
    """Simulate ``state.current_round`` and return the next state and the round's report.

    The input state is not changed. The same state, decisions and seed always give the
    same result.
    """
    if state.game_over:
        raise ValueError("the game is over")
    r = state.current_round
    work = state.model_copy(deep=True)

    events = _delivery_delays(work, seed)
    work, accepted, rejected = apply_decisions(work, decisions or [])
    _set_in_service(work)

    month = MonthSim(work, seed).run()
    energy = round_energy(work, month)
    economics = book_round(work, month, energy)
    steps = _step_reports(month, dict(energy.by_stage))
    bottleneck = _bottleneck(steps)
    i45 = evaluate(work, month, bottleneck)
    buffers = _buffer_reports(month)

    data = work.model_dump()
    if r >= TOTAL_ROUNDS:
        data["game_over"] = True
    else:
        data["current_round"] = r + 1
    new_state = FactoryState.model_validate(data)
    economics.committed_capex_eur = new_state.committed_capex_eur()

    held = [lot for lot in new_state.lots if lot.status is LotStatus.GERMINATION_HOLD]
    raw_waiting = sum(
        lot.tons
        for lot in new_state.lots
        if lot.stage is FlowStage.RAW_RECEIPT and lot.status is not LotStatus.SHIPPED
    )
    year, month_no = year_month(r)
    report = RoundReport(
        round=r,
        year=year,
        month=month_no,
        campaign=month.campaign,
        seed=seed,
        raw_arrived_t=month.raw_arrived_t,
        raw_waiting_t=raw_waiting,
        campaign_tons_raw=month.campaign_tons_raw,
        steps=steps,
        bottleneck=bottleneck,
        lots_in_hold=len(held),
        hold_tons=sum(lot.tons for lot in held),
        buffers=buffers,
        blocking_hours=sum(s.blocked_hours for s in steps),
        energy_kwh=energy.total_kwh,
        electricity_kwh=energy.electricity_kwh,
        heat_kwh=energy.heat_kwh,
        energy_kwh_per_t=(
            energy.total_kwh / month.campaign_tons_raw if month.campaign_tons_raw > 0 else None
        ),
        economics=economics,
        events=[*events, *month.events],
        accepted_decisions=accepted,
        rejected_decisions=rejected,
        industry45=i45,
        industry45_met=sum(s.met for s in i45),
        game_over=new_state.game_over,
    )
    return new_state, report


def run(
    state: FactoryState, rounds: int, seed: int = 0, plan: Plan | None = None
) -> tuple[FactoryState, list[RoundReport]]:
    """Simulate up to ``rounds`` rounds, taking each round's decisions from ``plan``."""
    reports: list[RoundReport] = []
    for _ in range(rounds):
        if state.game_over:
            break
        decisions = (plan or {}).get(state.current_round, [])
        state, report = simulate_round(state, decisions, seed)
        reports.append(report)
    return state, reports


def campaign_results(reports: list[RoundReport]) -> list[CampaignResult]:
    """Score components per campaign from a run's reports (SPEC.md#scoring)."""
    by_round = {rep.round: rep for rep in reports}
    results = []
    for campaign in range(1, int(RULES.campaigns.value) + 1):
        first, last = campaign_window(campaign)
        window = [by_round[r] for r in range(first, last + 1) if r in by_round]
        if not window:
            continue
        year = [
            by_round[r] for r in range(first, min(first + 11, TOTAL_ROUNDS) + 1) if r in by_round
        ]
        units = sum(rep.economics.units_sold for rep in year)
        opex = sum(rep.economics.opex_eur for rep in year)
        depreciation = sum(rep.economics.depreciation_eur for rep in year)
        results.append(
            CampaignResult(
                campaign=campaign,
                tons_raw=sum(rep.campaign_tons_raw for rep in window),
                units_sold=units,
                opex_eur=opex,
                depreciation_eur=depreciation,
                cost_per_unit_eur=(opex + depreciation) / units if units > 0 else None,
                industry45_met=window[-1].industry45_met,
            )
        )
    return results


def _stat(values: list[float]) -> Stat:
    return Stat(
        mean=statistics.fmean(values),
        std=statistics.pstdev(values) if len(values) > 1 else 0.0,
        min=min(values),
        max=max(values),
    )


def run_many(
    state: FactoryState, rounds: int, runs: int, seed: int = 0, plan: Plan | None = None
) -> MonteCarloSummary:
    """Monte Carlo: ``runs`` runs with seeds ``seed, seed + 1, ...``."""
    finals: list[FactoryState] = []
    per_run: list[list[CampaignResult]] = []
    for i in range(runs):
        final, reports = run(state, rounds, seed + i, plan)
        finals.append(final)
        per_run.append(campaign_results(reports))
    campaigns: list[CampaignStats] = []
    numbers = sorted({c.campaign for results in per_run for c in results})
    for number in numbers:
        results = [c for run_results in per_run for c in run_results if c.campaign == number]
        costs = [c.cost_per_unit_eur for c in results if c.cost_per_unit_eur is not None]
        campaigns.append(
            CampaignStats(
                campaign=number,
                tons_raw=_stat([c.tons_raw for c in results]),
                cost_per_unit_eur=_stat(costs) if costs else None,
                industry45_met=_stat([float(c.industry45_met) for c in results]),
            )
        )
    return MonteCarloSummary(
        runs=runs,
        seed=seed,
        rounds=rounds,
        campaigns=campaigns,
        capex_budget_remaining_eur=_stat([f.ledger.capex_budget.remaining_eur for f in finals]),
    )
