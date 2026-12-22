"""simulate_round, multi-round runs and Monte Carlo (SPEC.md#simulation)."""

from __future__ import annotations

import math
import random
import statistics
from typing import Any, Literal, NamedTuple

from ubs_sim.calendar import campaign_of, campaign_window, year_month
from ubs_sim.engine.decisions import apply_decisions
from ubs_sim.engine.economics import book_round, i45_effects, round_energy
from ubs_sim.engine.flow import DONE, MonthResult, MonthSim
from ubs_sim.engine.i45 import evaluate
from ubs_sim.engine.report import (
    BufferReport,
    CampaignResult,
    CampaignStats,
    MonteCarloSummary,
    QualityReport,
    RoundReport,
    SimEvent,
    Stat,
    StepReport,
    StoppedLots,
    WriteOffReport,
)
from ubs_sim.enums import CapexCategory, FlowStage, LotStatus, MachineStatus
from ubs_sim.figure import Figure
from ubs_sim.models import CapexEntry, FactoryState, Lot, SimParams
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, RULES, TOTAL_ROUNDS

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


class _FinalPrice(NamedTuple):
    ref_id: str
    label: str
    category: CapexCategory
    price: Figure
    useful_life: Figure | None


def _final_prices(state: FactoryState) -> list[_FinalPrice]:
    """Assets whose price becomes final this round: machines on delivery; buffers,
    buildings and utility units when ready."""
    r = state.current_round
    specs = {s.id: s for s in state.machine_catalog}
    out = []
    for m in state.machines:
        spec = specs.get(m.spec_id)
        if spec is not None and m.delivery_round(spec) == r:
            label = f"machine {m.id} ({spec.model})"
            out.append(
                _FinalPrice(
                    m.id, label, CapexCategory.MACHINES, spec.price_eur, spec.useful_life_years
                )
            )
    for b in state.buffers:
        if (
            b.ordered_round is not None
            and b.price_eur is not None
            and state.buffer_ready_round(b) == r
        ):
            out.append(
                _FinalPrice(
                    b.id,
                    f"buffer {b.id}",
                    CapexCategory.CONSTRUCTION,
                    b.price_eur,
                    b.useful_life_years,
                )
            )
    for bld in state.site.buildings:
        if not bld.existing and bld.price_eur is not None and bld.ready_round() == r:
            out.append(
                _FinalPrice(
                    bld.id,
                    f"building {bld.id}",
                    CapexCategory.CONSTRUCTION,
                    bld.price_eur,
                    bld.useful_life_years,
                )
            )
    for u in state.utilities.units:
        if u.ordered_round is not None and state.utility_unit_ready_round(u.id) == r:
            label = f"utility unit {u.id}"
            out.append(
                _FinalPrice(u.id, label, CapexCategory.UTILITIES, u.price_eur, u.useful_life_years)
            )
    return out


def _price_overruns(state: FactoryState, seed: int) -> list[SimEvent]:
    """An estimated price can turn out higher when it becomes final (SPEC.md#random-events).

    With a probability by the estimate's confidence (none counts as low), the asset costs
    a share more, drawn evenly between 0 and ``price_overrun_max_share``; the extra is
    booked as capex. A sourced price is final as it is. The budget may never be
    exceeded: an overrun is booked up to the free budget, and the event says what it
    could not cover.
    """
    r = state.current_round
    p = state.sim_params
    rng = random.Random(f"{seed}:{r}:overruns")
    budget = state.ledger.capex_budget
    events: list[SimEvent] = []
    for ref_id, label, category, price, life in _final_prices(state):
        if price.estimate is None:
            continue
        confidence = price.confidence or "low"
        if rng.random() >= p.price_overrun_probability[confidence].value:
            continue
        share = rng.uniform(0, p.price_overrun_max_share.value)
        amount = round(price.value * share, 2)
        # One euro stays free: the month's wage postings round by fractions of a cent.
        free = budget.budget_eur.value - state.committed_capex_eur() - 1.0
        booked = min(amount, math.floor(max(free, 0.0)))
        if booked > 0:
            budget.entries.append(
                CapexEntry(
                    round=r,
                    category=category,
                    amount_eur=booked,
                    description=f"price overrun: {label}",
                    ref_id=ref_id,
                    useful_life_years=life,
                )
            )
        detail = (
            f"{label}: final price EUR {price.value + amount:,.0f}, {share:.0%} over the "
            f"estimate of EUR {price.value:,.0f} ({confidence} confidence)"
        )
        if booked < amount:
            detail += f"; EUR {amount - booked:,.0f} not booked: the budget is used up"
        events.append(SimEvent(kind="price_overrun", subject=ref_id, detail=detail))
    return events


def _first_arrival_round(state: FactoryState, campaign: int) -> int | None:
    """First round of a campaign in which its contracted raw seed arrives."""
    p = state.sim_params
    if p.raw_supply_t_by_campaign[campaign].value <= 0:
        return None
    first, last = campaign_window(campaign)
    for r in range(first, last + 1):
        share = p.arrival_share_by_month.get(year_month(r)[1])
        if share is not None and share.value > 0:
            return r
    return None


def finished_pelleting(lot: Lot) -> bool:
    """Whether a lot is past pelleting (SPEC.md#raw-material-arrivals: the rest is lost)."""
    if lot.stage.order > FlowStage.PELLETING.order:
        return True
    if lot.stage is not FlowStage.PELLETING:
        return False
    return lot.status is not LotStatus.PROCESSING or lot.progress >= 1


def _purchase_lost(lots: list[Lot], params: SimParams) -> float:
    """What the raw material still in the lots was bought for: paid, and lost with them."""
    return sum(lot.raw_t * params.raw_price(lot.genetic_line) for lot in lots)


def _write_off_unfinished(
    state: FactoryState, campaign: int, kind: Literal["next_campaign", "end_of_game"]
) -> WriteOffReport | None:
    """Every lot that has not finished pelleting is lost (SPEC.md#raw-material-arrivals).

    Its raw seed was booked when it was bought, so only materials it carries are booked
    now (none before pelleting); the loss shows as fewer units sold.
    """
    lost = [lot for lot in state.lots if lot.status not in DONE and not finished_pelleting(lot)]
    if not lost:
        return None
    for lot in lost:
        lot.status = LotStatus.WRITTEN_OFF
        lot.location_id = None
        lot.progress = 0.0
        lot.available_at = None
    materials = sum(lot.materials_eur for lot in lost)
    return WriteOffReport(
        campaign=campaign,
        kind=kind,
        lots=len(lost),
        raw_t=sum(lot.raw_t for lot in lost),
        eur=round(materials, 2),
        materials_eur=round(materials, 2),
        purchase_eur=round(_purchase_lost(lost, state.sim_params), 2),
    )


def _book_unprocessed(state: FactoryState) -> tuple[float, list[SimEvent]]:
    """At the end of a campaign's window, its raw seed that never entered processing is
    booked at its purchase price: it was bought (SPEC.md#raw-material-purchases)."""
    r = state.current_round
    campaign = campaign_of(r)
    if campaign is None or campaign_window(campaign)[1] != r:
        return 0.0, []
    left = [
        lot
        for lot in state.lots
        if lot.campaign == campaign and lot.purchase_eur is None and lot.status not in DONE
    ]
    if not left:
        return 0.0, []
    p = state.sim_params
    for lot in left:
        lot.purchase_eur = p.raw_price(lot.genetic_line) * lot.intake_raw_t
    eur = sum(lot.purchase_eur or 0.0 for lot in left)
    tons = sum(lot.intake_raw_t for lot in left)
    event = SimEvent(
        kind="raw_unprocessed",
        subject=f"campaign {campaign}",
        detail=f"{len(left)} lot(s), {tons:,.1f} harvested t never entered processing in the "
        f"campaign; their purchase is booked as raw material (EUR {eur:,.0f})",
    )
    return eur, [event]


def _next_campaign_write_off(state: FactoryState) -> tuple[list[WriteOffReport], list[SimEvent]]:
    """At the start of a campaign's first arrival round: earlier seed not pelleted is lost."""
    r = state.current_round
    campaign = campaign_of(r)
    if campaign is None or _first_arrival_round(state, campaign) != r:
        return [], []
    write_off = _write_off_unfinished(state, campaign - 1, "next_campaign")
    if write_off is None:
        return [], []
    event = SimEvent(
        kind="raw_write_off",
        subject=f"campaign {write_off.campaign}",
        detail=f"{write_off.lots} lot(s), {write_off.raw_t:,.1f} raw t not pelleted before "
        f"campaign {campaign}'s raw seed arrived",
    )
    return [write_off], [event]


def _end_of_game_write_off(state: FactoryState) -> tuple[list[WriteOffReport], list[SimEvent]]:
    """After the last round is simulated: all seed not pelleted is lost."""
    r = state.current_round
    if r < TOTAL_ROUNDS:
        return [], []
    campaign = campaign_of(r) or int(RULES.campaigns.value)
    write_off = _write_off_unfinished(state, campaign, "end_of_game")
    if write_off is None:
        return [], []
    event = SimEvent(
        kind="end_of_game_write_off",
        subject=f"campaign {campaign}",
        detail=f"{write_off.lots} lot(s), {write_off.raw_t:,.1f} raw t not pelleted when the "
        "game ended",
    )
    return [write_off], [event]


def _forced_legacy_removal(state: FactoryState) -> list[SimEvent]:
    """Remove every legacy line still unscheduled at the deadline round.

    See SPEC.md#legacy-equipment: greenfield replaces all equipment by July, year 2.
    """
    r = state.current_round
    if r < LEGACY_REMOVAL_DEADLINE:
        return []
    events = []
    for step in state.process_steps:
        if step.legacy is not None and step.legacy.removal_round is None:
            step.legacy.removal_round = r
            events.append(
                SimEvent(
                    kind="forced_legacy_removal",
                    subject=step.stage.value,
                    detail=f"legacy {step.stage.value} removed in round {r}: no removal was "
                    f"scheduled by the deadline (round {LEGACY_REMOVAL_DEADLINE})",
                )
            )
    return events


def _waiting_events(state: FactoryState) -> list[SimEvent]:
    """One event per commissioned machine that waits for utility capacity this round."""
    events = []
    for machine_id, short in state.utility_shortfalls().items():
        if short:
            events.append(
                SimEvent(
                    kind="waiting_for_utilities",
                    subject=machine_id,
                    detail=f"commissioned but short of {', '.join(k.value for k in short)}",
                )
            )
    return events


def _asset_ready_round(state: FactoryState, ref_id: str) -> int | None:
    """Round the referenced asset entered service (machines: first operational round)."""
    for m in state.machines:
        if m.id == ref_id:
            operational = state.machine_status(m) is MachineStatus.OPERATIONAL
            return state.current_round if operational else None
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
    for stage in sorted(month.lines, key=lambda s: s.order):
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


def _quality_write_offs(
    month: MonthResult, params: SimParams
) -> tuple[list[WriteOffReport], list[SimEvent]]:
    """Good seed lost in the steps (process loss) and lots under the sales minimum
    (SPEC.md#lot-quality). The raw seed was booked when it was bought, so only the
    materials in stopped lots are booked here; the purchase lost is reported."""
    sorted_out: dict[int | None, list[float]] = {}
    for (campaign, _), (lots, raw_t, purchase) in month.sorted_out.items():
        entry = sorted_out.setdefault(campaign, [0.0, 0.0, 0.0])
        entry[0] += lots
        entry[1] += raw_t
        entry[2] += purchase
    reports = [
        WriteOffReport(
            campaign=c, kind="sorted_out", lots=int(n), raw_t=t, eur=0.0, purchase_eur=round(e, 2)
        )
        for c, (n, t, e) in sorted(sorted_out.items(), key=lambda kv: kv[0] or 0)
        if t > 0
    ]
    below: dict[tuple[int | None, FlowStage | None], list[Lot]] = {}
    for lot in month.below_minimum:
        below.setdefault((lot.campaign, lot.stopped_after), []).append(lot)
    for (c, stage), lots in sorted(
        below.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1].order if kv[0][1] else 0)
    ):
        materials = sum(lot.materials_eur for lot in lots)
        reports.append(
            WriteOffReport(
                campaign=c,
                kind="below_germination",
                lots=len(lots),
                raw_t=sum(lot.raw_t for lot in lots),
                eur=round(materials, 2),
                stage=stage,
                materials_eur=round(materials, 2),
                purchase_eur=round(_purchase_lost(lots, params), 2),
            )
        )
    events = []
    if month.below_minimum:
        where = "; ".join(
            f"after {stage.value}: {s.lots} lot(s), {s.raw_t:,.1f} raw t"
            for stage, s in _stopped(month.below_minimum, params).items()
        )
        events.append(
            SimEvent(
                kind="below_germination",
                subject="germination tests",
                detail=f"below the minimum germination for sale, stopped: {where}",
            )
        )
    return reports, events


def _stopped(lots: list[Lot], params: SimParams) -> dict[FlowStage, StoppedLots]:
    """Stopped lots by the step after which they were stopped, in flow order, with what
    they cost and gave nothing for: the purchase of their raw seed and their materials."""
    out: dict[FlowStage, StoppedLots] = {}
    for lot in sorted(lots, key=lambda x: (x.stopped_after or x.stage).order):
        stage = lot.stopped_after or lot.stage
        prev = out.get(stage, StoppedLots(lots=0, raw_t=0.0, eur=0.0))
        out[stage] = StoppedLots(
            lots=prev.lots + 1,
            raw_t=prev.raw_t + lot.raw_t,
            eur=prev.eur + lot.raw_t * params.raw_price(lot.genetic_line) + lot.materials_eur,
        )
    return out


def _quality_report(state: FactoryState, month: MonthResult) -> QualityReport:
    def weighted(pairs: list[tuple[float, float]]) -> float | None:
        total = sum(t for t, _ in pairs)
        return sum(t * v for t, v in pairs) / total if total > 0 else None

    stock = [lot for lot in state.lots if lot.status not in DONE]
    sorted_out: dict[FlowStage, float] = {}
    for (_, stage), (_, raw_t, _) in month.sorted_out.items():
        sorted_out[stage] = sorted_out.get(stage, 0.0) + raw_t
    p = state.sim_params
    return QualityReport(
        min_sales_germination_pct=state.sim_params.min_sales_germination_pct.value,
        sold_germination_pct=weighted(month.sold_germination),
        stock_germination_pct=weighted(
            [(lot.tons, lot.germination_pct) for lot in stock if lot.germination_pct is not None]
        ),
        stock_waste_share=weighted([(lot.tons, lot.waste_share) for lot in stock]),
        sorted_out_raw_t=sorted_out,
        stopped=_stopped(month.below_minimum, p),
        below_minimum_lots=len(month.below_minimum),
        below_minimum_raw_t=sum(lot.raw_t for lot in month.below_minimum),
        yield_to_pelleting=month.pelleting_seed_t / month.pelleting_intake_t
        if month.pelleting_intake_t > 0
        else None,
        yield_cap=p.yield_cap,
    )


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

    write_offs, events = _next_campaign_write_off(work)
    events += _delivery_delays(work, seed)
    events += _price_overruns(work, seed)  # after the delays: they move deliveries
    work, accepted, rejected = apply_decisions(work, decisions or [])
    events += _forced_legacy_removal(work)
    _set_in_service(work)
    events += _waiting_events(work)

    month = MonthSim(work, seed).run()
    quality_write_offs, quality_events = _quality_write_offs(month, work.sim_params)
    write_offs += quality_write_offs
    events += quality_events
    unprocessed_eur, unprocessed_events = _book_unprocessed(work)
    events += unprocessed_events
    end_write_offs, end_events = _end_of_game_write_off(work)
    write_offs += end_write_offs
    written_off_t = sum(w.raw_t for w in write_offs)
    energy = round_energy(work, month)
    economics = book_round(
        work,
        month,
        energy,
        written_off_eur=sum(w.eur for w in write_offs),
        raw_material_eur=month.raw_purchased_eur + unprocessed_eur,
    )
    steps = _step_reports(month, dict(energy.by_stage))
    bottleneck = _bottleneck(steps)
    i45 = evaluate(work, month, bottleneck)
    effects = i45_effects(work, month, energy)
    buffers = _buffer_reports(month)

    data = work.model_dump()
    if bottleneck is not None:
        data["bottleneck_by_round"][r] = bottleneck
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
        if lot.stage is FlowStage.RAW_RECEIPT and lot.status not in DONE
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
        raw_written_off_t=written_off_t,
        write_offs=write_offs,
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
        quality=_quality_report(new_state, month),
        events=[*events, *month.events, *end_events],
        accepted_decisions=accepted,
        rejected_decisions=rejected,
        industry45=i45,
        industry45_met=sum(s.met for s in i45),
        industry45_effects=effects,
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
        # A write-off belongs to the campaign whose raw seed was lost, not to the
        # campaign year in which it is booked.
        booked_in_year = sum(w.eur for rep in year for w in rep.write_offs)
        own = [w for rep in reports for w in rep.write_offs if w.campaign == campaign]
        own += [w for rep in year for w in rep.write_offs if w.campaign is None]
        lost_t = sum(w.raw_t for w in own)
        lost_eur = sum(w.eur for w in own)
        opex = sum(rep.economics.opex_eur for rep in year) - booked_in_year + lost_eur
        depreciation = sum(rep.economics.depreciation_eur for rep in year)
        results.append(
            CampaignResult(
                campaign=campaign,
                tons_raw=sum(rep.campaign_tons_raw for rep in window),
                raw_written_off_t=lost_t,
                units_sold=units,
                opex_eur=opex,
                depreciation_eur=depreciation,
                cost_per_unit_eur=(opex + depreciation) / units if units > 0 else None,
                industry45_met=window[-1].industry45_met,
                industry45=window[-1].industry45,
                industry45_round=window[-1].round,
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
