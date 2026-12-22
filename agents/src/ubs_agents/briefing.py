"""What every agent sees at the start of a round: a compact view of the state, last
month's report, the team notebook (numbered, so the project manager can close items),
the questions for UBS with their answers, the research catalog and the supplier websites
to fetch. All deterministic (no LLM)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from ubs_agents.config import AgentConfig, Supplier
from ubs_agents.deadlines import deadlines_text, latest_order_round
from ubs_agents.estimates import open_reserves
from ubs_agents.planning import planning_text
from ubs_agents.price_catalog import PriceCatalog
from ubs_agents.price_catalog import briefing_text as prices_text
from ubs_agents.research_catalog import ResearchCatalog
from ubs_agents.research_catalog import briefing_text as catalog_text
from ubs_agents.schemas import Notebook
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim import FactoryState
from ubs_sim.calendar import campaign_of, campaign_window, year_month
from ubs_sim.engine import RoundReport
from ubs_sim.engine.coverage import coverage
from ubs_sim.engine.shifts import campaign_end, legacy_rate_raw_t_per_h
from ubs_sim.enums import (
    ADDABLE_PLACES,
    ADDABLE_STAGES,
    YEAR_ROUND_STAGES,
    CostCenter,
    FlowStage,
    I45Requirement,
    LotStatus,
    MachineStatus,
    OpexCategory,
)
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, TOTAL_ROUNDS

MONTHS = "January February March April May June July August September October November December"


def month_name(round_: int) -> str:
    return MONTHS.split()[year_month(round_)[1] - 1]


def _eur(value: float) -> str:
    return f"EUR {value:,.0f}"


def state_summary(state: FactoryState, reserve_shares: dict[str, float] | None = None) -> str:
    r = state.current_round
    year, _ = year_month(r)
    campaign = campaign_of(r)
    lines = [
        f"## State at the start of round {r} ({month_name(r)}, year {year}) of {TOTAL_ROUNDS}",
    ]
    if campaign:
        first, last = campaign_window(campaign)
        lines.append(f"Campaign {campaign} is running (rounds {first}-{last}).")
    else:
        upcoming = [c for c in (1, 2, 3) if campaign_window(c)[0] > r]
        if upcoming:
            lines.append(
                f"No campaign now; campaign {upcoming[0]} starts in round "
                f"{campaign_window(upcoming[0])[0]}."
            )
    lines.append(f"Legacy removal deadline: round {LEGACY_REMOVAL_DEADLINE} (all steps).")
    lines += ["", "### Calendar (1 round = 1 month; round 1 = January, year 1)"]
    for c in (1, 2, 3):
        first, last = campaign_window(c)
        end = campaign_end(state.start_date, c)
        cutoff = end - timedelta(days=state.intake_cutoff_days(c))
        cutoff_round = (cutoff.year - state.start_date.year) * 12 + cutoff.month
        lines.append(
            f"- Campaign {c}: rounds {first}-{last} ({month_name(first)} year "
            f"{year_month(first)[0]} to {month_name(last)} year {year_month(last)[0]}); "
            f"cleaning takes no new lots from {cutoff:%d %B} year {year_month(cutoff_round)[0]} "
            f"(round {cutoff_round}, intake cutoff {state.intake_cutoff_days(c)} days)."
        )
    lines.append(
        "- Raw seed is bought per harvested ton at its genetic line's price (see Yield and "
        "raw seed). Seed not pelleted when the next campaign's seed starts to arrive "
        "(August) is lost: it was bought already and gives no units."
    )

    budget = state.ledger.capex_budget
    committed = state.committed_capex_eur()
    lines += [
        "",
        "### Budget",
        f"- Capex budget {_eur(budget.budget_eur.value)}, booked {_eur(budget.spent_eur)}, "
        f"committed {_eur(committed)} (incl. project wages to round {TOTAL_ROUNDS}: "
        f"{_eur(state.committed_wages_eur())}).",
        f"- Free to commit now: {_eur(budget.budget_eur.value - committed)}.",
    ]
    if reserve_shares:
        held = sum(x.reserve_eur for x in open_reserves(state, reserve_shares))
        shares = ", ".join(f"{k} +{v:.0%}" for k, v in reserve_shares.items())
        lines.append(
            f"- Reserve for undelivered equipment bought at estimated prices: {_eur(held)} "
            f"({shares} of the estimated price). Free after the reserve: "
            f"{_eur(budget.budget_eur.value - committed - held)}."
        )

    lines += ["", "### Staff (agents are the non-operator staff)"]
    for s in state.staff:
        if not s.employed_in(r):
            continue
        extra = f", {s.hours_per_month:g} h/month, {s.specialty}" if s.hours_per_month else ""
        center = "capex" if s.cost_center is CostCenter.PROJECT else "opex"
        lines.append(f"- {s.id}: {s.role.value} ({center}{extra})")

    specs = {s.id: s for s in state.machine_catalog}
    lines += ["", *flow_text(state), "", *yield_text(state), "", *industry45_text(state)]
    lines += [
        "",
        "### Process steps",
        "Legacy capacity is today's plant (raw-seed tons; the rate spreads it over the "
        "working hours of campaign 1, or of a year for year-round steps). Compare the "
        "capacity of any machine you find with it.",
    ]
    for step in state.process_steps:
        legacy = step.legacy
        if legacy is None:
            legacy_text = "no legacy"
        elif legacy.removal_round is None:
            legacy_text = "legacy running, removal not scheduled"
        elif legacy.removal_round <= r:
            legacy_text = f"legacy removed in round {legacy.removal_round}"
        else:
            legacy_text = f"legacy until round {legacy.removal_round} (zone {legacy.zone_id})"
        if legacy is not None:
            per = "year" if step.stage in YEAR_ROUND_STAGES else "campaign"
            rate = legacy_rate_raw_t_per_h(step.stage, legacy, state.start_date, state.sim_params)
            legacy_text += (
                f", capacity {legacy.capacity_t_per_campaign.value:,.0f} raw t per {per} "
                f"= {rate:.2f} raw t per working hour"
            )
        lines.append(f"- {step.stage.value}: {legacy_text}; lines: {len(step.lines)}")
        for line in step.lines:
            on_line = [m for m in state.machines if m.line_id == line.id]
            parts = []
            for m in on_line:
                spec = specs.get(m.spec_id)
                status = state.machine_status(m).value if spec else "unknown spec"
                ready = m.ready_round(spec) if spec else None
                parts.append(f"{m.id} [{m.spec_id}, {status}, ready round {ready}]")
            lines.append(f"  - {line.id}: {', '.join(parts) or 'no machines'}")
    off_line = [m for m in state.machines if m.line_id is None]
    if off_line:
        lines.append(
            "- off-line machines: "
            + ", ".join(f"{m.id} [{m.spec_id}, {state.machine_status(m).value}]" for m in off_line)
        )

    if state.machine_catalog:
        lines += ["", "### Machine catalog"]
        for spec in state.machine_catalog:
            cap = f"{spec.capacity_t_per_h.value:g} t/h" if spec.capacity_t_per_h else "-"
            lines.append(
                f"- {spec.id}: {spec.manufacturer} {spec.model}, {spec.category.value}, "
                f"{spec.stage.value if spec.stage else '-'}, {cap}, "
                f"{_eur(spec.price_eur.value)}, lead {spec.lead_time_months.value:g} months"
            )

    lines += ["", "### Site"]
    for b in state.site.buildings:
        area = sum(z.area_m2.value for z in state.site.zones if z.building_id == b.id)
        ready = b.ready_round()
        lines.append(
            f"- {b.id} ({'existing' if b.existing else f'new, ready round {ready}'}): "
            f"{b.footprint_m2:,.0f} m2, clear height {b.ceiling_height_m.value:g} m, "
            f"zoned {area:,.0f} m2"
        )
    for z in state.site.zones:
        lines.append(
            f"  - zone {z.id}: {z.kind.value}, {z.area_m2.value:,.0f} m2, ATEX {z.atex_zone.value}"
        )
    free_plot = state.site.plot.area_m2 - sum(b.footprint_m2 for b in state.site.buildings)
    lines.append(f"- free plot area: {free_plot:,.0f} m2")

    if state.buffers:
        lines += ["", "### Buffers"]
        for b in state.buffers:
            route = f"{b.from_stage.value if b.from_stage else '*'} -> "
            route += b.to_stage.value if b.to_stage else "*"
            lines.append(
                f"- {b.id}: {b.kind.value}, {b.capacity_t.value:g} t, {route}, zone {b.zone_id}, "
                f"ready round {state.buffer_ready_round(b)}"
            )

    lines += ["", "### Utilities (capacity / demand of commissioned machines, now)"]
    for kind, (capacity, demand) in state.utility_balance().items():
        lines.append(f"- {kind.value}: {capacity:g} / {demand:g}")
    for unit in state.utilities.units:
        lines.append(
            f"  - {unit.id}: {unit.kind.value} {unit.capacity.value:g}, ready round "
            f"{state.utility_unit_ready_round(unit.id)}"
        )
    waiting = [mid for mid, short in state.utility_shortfalls().items() if short]
    if waiting:
        lines.append(f"- waiting for utilities: {', '.join(waiting)}")

    tons: dict[str, float] = defaultdict(float)
    for lot in state.lots:
        if lot.status in (LotStatus.SHIPPED, LotStatus.WRITTEN_OFF, LotStatus.REJECTED):
            continue
        if lot.stage is FlowStage.RAW_RECEIPT:
            tons["raw seed waiting"] += lot.raw_t
        elif lot.stage.order < FlowStage.PELLETING.order or lot.status is LotStatus.PROCESSING:
            tons[f"in process ({lot.stage.value})"] += lot.raw_t
        else:
            tons["pelleted stock and later"] += lot.raw_t
    lines += ["", "### Seed (raw-equivalent tons)"]
    lines += [f"- {k}: {v:,.0f} t" for k, v in sorted(tons.items())] or ["- none"]
    supply = state.sim_params.raw_supply_t_by_campaign
    lines.append(
        "- contracted raw seed: "
        + ", ".join(f"campaign {c}: {f.value:,.0f} t" for c, f in sorted(supply.items()))
    )
    cutoffs = {c.campaign: c.days_before_end for c in state.intake_cutoffs}
    lines.append(
        f"- intake cutoff (days before campaign end): default "
        f"{state.sim_params.intake_cutoff_days.value:g}, set {cutoffs or 'none'}"
    )
    return "\n".join(lines)


def _places(stage: FlowStage) -> str:
    """Where an added step may stand (its first place is the default)."""
    places = " or ".join(f"after {p.value}" for p in ADDABLE_PLACES[stage])
    return places + (", for all lots" if stage is FlowStage.PRIMING else "")


def flow_text(state: FactoryState) -> list[str]:
    """The flow and lot quality (SPEC.md#process-flow, SPEC.md#lot-quality)."""
    present = {s.stage: s for s in state.process_steps}
    specs = {s.id: s for s in state.machine_catalog}
    running = {
        m.line_id
        for m in state.machines
        if m.line_id is not None
        and specs.get(m.spec_id) is not None
        and state.machine_status(m) is MachineStatus.OPERATIONAL
    }
    route = []
    for stage in sorted(present, key=state.flow_position):
        step = present[stage]
        if stage in ADDABLE_STAGES:
            runs = any(line.id in running for line in step.lines)
            place = step.after.value if step.after else "?"
            bypass = "" if runs else "; bypassed until a line runs"
            route.append(f"{stage.value} (added after {place}{bypass})")
        else:
            route.append(
                stage.value + (" (lots that need it)" if stage is FlowStage.STEEPING else "")
            )
    addable = [
        f"{s.value} ({_places(s)})"
        for s in sorted(ADDABLE_STAGES - set(present), key=lambda s: s.order)
    ]
    p = state.sim_params
    materials = ", ".join(
        f"{stage.value} {figure.value:g}"
        for stage, figure in sorted(p.materials_eur_per_t.items(), key=lambda kv: kv[0].order)
    )
    inherent = " and ".join(
        s.value for s in sorted(p.inherent_yield_by_stage, key=lambda s: s.order)
    )
    return [
        "### Flow and lot quality",
        f"- Flow: raw_receipt -> {' -> '.join(route)} -> shipping.",
        f"- Steps you can add (add_process_step with `after`, its place; remove_process_step "
        f"while no machine stands on its lines; one place at a time): "
        f"{', '.join(addable) or 'none left'}. An added step stands right after its place, "
        "before that step's germination test: the lot is tested after the added step.",
        f"- Raw seed at intake (estimates): germination {p.raw_germination_pct.value:g} % "
        f"(sd {p.raw_germination_sd_pct.value:g}), waste {p.raw_waste_share.value:.0%} of the "
        f"mass (sd {p.raw_waste_sd.value:.0%}). Every germination test checks the lot: one "
        f"under {p.min_sales_germination_pct.value:g} % is stopped there: its raw seed was "
        "bought already and gives no units, and the materials it carries are written off.",
        f"- Materials (estimates, EUR per t of mass into the step, Q-021): {materials}. A lot "
        "carries them from the steps it goes through. They are opex in the round it is sold "
        "(so in cost per unit), or its write-off when it is stopped; never both.",
        f"- Stopped so far, by the step after which the test stopped them (raw t; their "
        f"purchase and materials, lost): {stops_text(state)}.",
        "- A machine spec may give mass_yield, seed_reject_share, waste_removal_share and "
        "germination_effect_pts (Figures, from its datasheet); a line without them keeps the "
        "step's default (its mass yield; no rejects, no effect on germination). At "
        f"{inherent} the raw material sets the mass yield, so a machine's mass_yield does not "
        "apply there; its seed_reject_share is the share of the good seed the line loses.",
    ]


def yield_text(state: FactoryState) -> list[str]:
    """Yield to pelleting against the cap the raw material sets, and what lost seed costs
    per genetic line (SPEC.md#lot-quality, SPEC.md#raw-material-purchases)."""
    p = state.sim_params
    stages = sorted(p.inherent_yield_by_stage, key=lambda s: s.order)
    pellet = p.stage_yield(FlowStage.PELLETING)

    def losses(legacy: bool) -> str:
        return ", ".join(f"{s.value} {p.seed_loss(s, legacy):.0%}" for s in stages)

    def mass_after(loss: dict[FlowStage, float]) -> list[float]:
        out, mass = [], 1.0
        for s in stages:
            mass *= p.line_yield(s, loss[s])
            out.append(mass)
        return [*out, mass * pellet]

    today = mass_after({s: p.seed_loss(s, legacy=True) for s in stages})
    new = mass_after({s: p.seed_loss(s, legacy=False) for s in stages})
    cap = mass_after(dict.fromkeys(stages, 0.0))
    steps = [*(s.value for s in stages), "pelleting"]
    masses = "; ".join(
        f"after {name} {a:.2f} / {b:.2f} / {c:.2f}"
        for name, a, b, c in zip(steps, today, new, cap, strict=True)
    )
    units = [m[-1] * p.units_per_t for m in (today, new, cap)]
    prices = sorted(p.raw_purchase_eur_per_t_by_line.items(), key=lambda kv: -kv[1].value)
    per_line = ", ".join(
        f"{line} {f.value:,.0f} ({f.value / units[0]:.1f} / {f.value / units[2]:.1f})"
        for line, f in prices
    )
    inherent = ", ".join(f"{s.value} {p.inherent_yield(s):.0%}" for s in stages)
    return [
        "### Yield and raw seed",
        "- Yield to pelleting = seed mass into pelleting / harvested raw t. The raw material "
        f"allows at most {p.yield_cap:.1%}: {inherent} of the mass at best (estimates, Q-023, "
        "Q-024). That inherent loss (sticks, stones, dirt, foreign seed, multigerm, off-size "
        "seed, husk) is expected and costs nothing extra.",
        "- Process loss: the share of the good seed a step loses on top. Today's plant: "
        f"{losses(True)}, so {p.yield_to_pelleting(True):.1%} reaches pelleting (UBS: about "
        f"20 %). New lines without a datasheet figure: {losses(False)}, so "
        f"{p.yield_to_pelleting(False):.1%}. A machine's seed_reject_share replaces the default.",
        "- Mass per harvested t, today / new lines / cap (size new lines by it: their capacity "
        f"is t/h of input mass): {masses}. Units per harvested t: "
        f"{units[0]:.0f} / {units[1]:.0f} / {units[2]:.0f}.",
        "- Raw seed is bought per harvested t at its genetic line's price (estimates, Q-022), "
        "booked as raw material when a lot enters its first process step, or at the end of "
        "its campaign if it never does. Seed lost later (process loss, stopped, not pelleted "
        "in time) is not booked again: it gives no units, so its price is wasted. Price per "
        "harvested t, dearest first, with the raw material per unit sold today / at the cap "
        f"(EUR): {per_line}.",
    ]


def industry45_text(state: FactoryState) -> list[str]:
    """What Industry 4.5 does to the running plant, where it is covered, with this state's
    estimates (SPEC.md#industry-45-effects), and where it is covered now."""
    fx = state.sim_params.industry45_effects
    cov = coverage(state)

    def steps(requirement: I45Requirement) -> str:
        names = [
            s.value for s in sorted(cov.steps, key=lambda s: s.order) if cov.covers(s, requirement)
        ]
        return ", ".join(names) or "none"

    return [
        "### Industry 4.5 effects (estimates; they apply where the requirement is covered)",
        "- A step is covered when an operational machine on one of its running lines "
        "contributes the requirement (legacy lines never are). A partial investment pays in part.",
        f"- inline_quality (per step): process loss -{fx.inline_quality_loss_cut.value:.0%} "
        f"(interval {fx.inline_quality_loss_cut.interval}), at cleaning and grinding. THE MOST "
        "UNCERTAIN AND THE MOST VALUABLE EFFECT: raw seed is about three quarters of cost per "
        "unit, so a little yield outweighs all the other effects together; low confidence, "
        "Q-023/Q-024. Covered now: " + steps(I45Requirement.INLINE_QUALITY) + ".",
        f"- no_manual_entry / lot_traceability (per step): operator cost "
        f"-{fx.no_manual_entry_staff_cut.value:.0%} / -{fx.lot_traceability_staff_cut.value:.0%}.",
        f"- predictive_maintenance (per process machine: its spec, or a condition-monitoring "
        f"kit ordered with order_machine and monitors=<machine id>): MTBF "
        f"x{fx.predictive_mtbf_factor.value:g}, MTTR x{fx.predictive_mttr_factor.value:g}, "
        f"maintenance -{fx.predictive_maintenance_cut.value:.0%}; it also meets requirement 5 "
        "for machines bought without it. Monitored now: "
        + (", ".join(sorted(cov.monitored)) or "none")
        + ".",
        f"- erp_to_line (all new lines while an MES or similar runs): changeovers and "
        f"cleanouts -{fx.erp_changeover_cut.value:.0%}. Now: {'yes' if cov.erp else 'no'}.",
        f"- energy_per_ton (per step): energy -{fx.energy_cut.value:.0%}.",
        f"- The laboratory's rapid tests (a lab instrument's rapid_test_steps: X-ray, "
        f"multispectral): the germination hold after those steps "
        f"-{fx.rapid_test_hold_cut_days.value:g} days. Now: "
        + (", ".join(s.value for s in sorted(cov.rapid_steps, key=lambda s: s.order)) or "none")
        + ".",
        "- Time saved (fewer stops, shorter changeovers) is worth money only where capacity "
        "is tight; with spare capacity it buys nothing.",
    ]


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f} %"


def stops_text(state: FactoryState) -> str:
    """Lots stopped under the sales minimum in all rounds so far, by step, flow order,
    with what they cost and gave nothing for: their raw seed's purchase and materials."""
    p = state.sim_params
    by_stage: dict[FlowStage, list[float]] = {}
    for lot in state.lots:
        if lot.stopped_after is not None:
            entry = by_stage.setdefault(lot.stopped_after, [0, 0.0, 0.0])
            entry[0] += 1
            entry[1] += lot.raw_t
            entry[2] += lot.raw_t * p.raw_price(lot.genetic_line) + lot.materials_eur
    return (
        "; ".join(
            f"after {stage.value} {int(n)} lot(s), {t:,.1f} raw t, {_eur(eur)}"
            for stage, (n, t, eur) in sorted(by_stage.items(), key=lambda kv: kv[0].order)
        )
        or "none"
    )


def report_summary(report: RoundReport | None) -> str:
    if report is None:
        return "## Last month\nNo round has been simulated yet."
    e = report.economics
    lines = [
        f"## Last month: round {report.round} ({month_name(report.round)}, year {report.year})",
        f"- Raw seed finished in pelleting (campaign measure): {report.campaign_tons_raw:,.0f} t; "
        f"raw arrived {report.raw_arrived_t:,.0f} t; raw waiting {report.raw_waiting_t:,.0f} t; "
        f"raw seed lost {report.raw_written_off_t:,.0f} t (bought already; gives no units).",
        f"- Sold {e.tons_sold:,.0f} t ({e.units_sold:,.0f} units); cost per unit "
        f"{'-' if e.cost_per_unit_eur is None else f'EUR {e.cost_per_unit_eur:.2f}'}.",
        f"- Opex {_eur(e.opex_eur)} (raw seed bought "
        f"{_eur(e.opex_by_category.get(OpexCategory.RAW_MATERIAL, 0.0))}), capex "
        f"{_eur(e.capex_eur)}, depreciation "
        f"{_eur(e.depreciation_eur)}, budget left {_eur(e.capex_budget_remaining_eur)}.",
        f"- Bottleneck: {report.bottleneck.value if report.bottleneck else 'none'}; "
        f"lots in germination hold: {report.lots_in_hold}; blocked hours: "
        f"{report.blocking_hours:,.0f}.",
        f"- Industry 4.5 met: {report.industry45_met}/7."
        + (
            " Effects: "
            + "; ".join(
                f"{e.effect} ({e.detail}"
                + (f", saved {_eur(e.saved_eur)}" if e.saved_eur else "")
                + ")"
                for e in report.industry45_effects
            )
            + "."
            if report.industry45_effects
            else ""
        ),
    ]
    q = report.quality
    sorted_out = ", ".join(f"{s.value} {t:,.1f} t" for s, t in q.sorted_out_raw_t.items())
    to_pelleting = "-" if q.yield_to_pelleting is None else f"{q.yield_to_pelleting:.1%}"
    stopped = "; ".join(
        f"after {stage.value} {s.lots} lot(s), {s.raw_t:,.1f} raw t, {_eur(s.eur)}"
        for stage, s in q.stopped.items()
    )
    lines.append(
        f"- Quality: germination of what was sold {_pct(q.sold_germination_pct)}, of the "
        f"lots in the plant {_pct(q.stock_germination_pct)}; waste in the plant "
        f"{'-' if q.stock_waste_share is None else f'{q.stock_waste_share:.1%}'}; stopped "
        f"under the sales minimum ({q.min_sales_germination_pct:g} %): {stopped or 'none'}; "
        f"process loss (good seed lost, raw t): {sorted_out or 'none'}; yield to pelleting "
        f"{to_pelleting} (cap {q.yield_cap:.1%})."
    )
    running = [s for s in report.steps if s.scheduled_hours > 0]
    if running:
        lines.append(
            "- Steps: "
            + "; ".join(
                f"{s.stage.value} {s.equipment} {s.utilization:.0%} util, {s.raw_t_out:,.0f} t"
                for s in running
            )
        )
    kinds = Counter(ev.kind for ev in report.events)
    if kinds:
        lines.append("- Events: " + ", ".join(f"{k} x{n}" for k, n in kinds.items()))
        for ev in report.events:
            if ev.kind != "breakdown":
                lines.append(f"  - {ev.kind} {ev.subject}: {ev.detail}")
    for d in report.rejected_decisions:
        lines.append(f"- Rejected by the simulator: {d.action}: {d.detail}")
    return "\n".join(lines)


def notebook_text(notebook: Notebook) -> str:
    """The notebook; plan items and open questions are numbered (P1, O1, ...)."""
    sections = [
        ("Plan", "P", notebook.plan),
        ("Open questions", "O", notebook.open_questions),
        ("Assumptions", "", notebook.assumptions),
        ("Earlier decisions", "", notebook.decisions),
    ]
    lines = ["## Team notebook"]
    for title, prefix, items in sections:
        lines.append(f"### {title}")
        lines += [
            f"- [{prefix}{i}] {item}" if prefix else f"- {item}"
            for i, item in enumerate(items, start=1)
        ] or ["- (empty)"]
    if notebook.lessons:
        lines.append(
            "### Lessons from earlier campaigns (the campaign retros; use them in this campaign)"
        )
        lines += [f"- {item}" for item in notebook.lessons]
    return "\n".join(lines)


def facts_text(notebook: Notebook, max_facts: int = 10) -> str:
    """The known facts, numbered (F1, ...): settled, not to be researched again."""
    lines = [
        f"## Known facts (settled; the project manager adds and closes them, at most "
        f"{max_facts}, numbered F1, F2, ...)",
    ]
    lines += [f"- [F{i}] {fact}" for i, fact in enumerate(notebook.facts, start=1)] or [
        "- (none yet)"
    ]
    return "\n".join(lines)


def ubs_text(questions: QuestionsFile) -> str:
    """Answers from UBS replace the team's estimates; open questions are not asked again."""
    lines = ["## Questions for UBS (data/questions_for_ubs.md, in Danish)"]
    answered = [q for q in questions.all if q.answered]
    if answered:
        lines.append("### Answers from UBS: use these instead of any estimate")
        for q in answered:
            note = "" if q.applied else " (not applied to the model values yet)"
            lines.append(f"- {q.id}: {q.text} -> {q.answer}{note}")
    waiting = [q for q in questions.open if not q.answered]
    if waiting:
        lines.append("### Asked, no answer yet: work with the team's estimate, do not ask again")
        lines += [f"- {q.id}: {q.text} Team estimate: {q.estimate}" for q in waiting]
    if len(lines) == 1:
        lines.append("- (none yet)")
    return "\n".join(lines)


def suppliers_text(suppliers: list[Supplier]) -> str:
    lines = [
        "## Supplier websites",
        "Starting points for equipment data. Fetch them directly with web_fetch and follow "
        "their product pages and datasheets (capacity, kW, utilities, dimensions); when a "
        'datasheet is not linked, search "<supplier> <machine> datasheet pdf". Other '
        "suppliers are fine too.",
    ]
    lines += [f"- {s.name}: {s.url} ({s.offers})" for s in suppliers]
    return "\n".join(lines)


def briefing(
    state: FactoryState,
    report: RoundReport | None,
    notebook: Notebook,
    questions: QuestionsFile | None = None,
    reserve_shares: dict[str, float] | None = None,
    suppliers: list[Supplier] | None = None,
    catalog: ResearchCatalog | None = None,
    config: AgentConfig | None = None,
    prices: PriceCatalog | None = None,
) -> str:
    parts = [
        state_summary(state, reserve_shares),
        deadlines_text(state),
        planning_text(state),
        report_summary(report),
    ]
    max_facts = config.limits.notebook_max_facts if config else 10
    parts += [facts_text(notebook, max_facts), notebook_text(notebook)]
    parts = [p for p in parts if p]
    if questions is not None:
        parts.append(ubs_text(questions))
    if prices is not None:
        parts.append(prices_text(prices, questions))
    if catalog is not None or suppliers:
        parts.append(research_sections(state, catalog, suppliers, config, report))
    return "\n\n".join(parts)


def research_sections(
    state: FactoryState,
    catalog: ResearchCatalog | None,
    suppliers: list[Supplier] | None,
    config: AgentConfig | None = None,
    report: RoundReport | None = None,
) -> str:
    """What only the research calls need: the research catalog (last round's bottleneck
    first, see ``research_catalog.briefing_selection``) and the supplier sites."""
    parts = []
    if catalog is not None:
        entries = config.limits.catalog_briefing_entries if config else 30
        figures = config.limits.catalog_briefing_figures if config else 6
        parts.append(catalog_text(catalog, state, entries, figures, report))
    if suppliers:
        parts.append(suppliers_text(suppliers))
    return "\n\n".join(parts)


__all__ = ["briefing", "deadlines_text", "latest_order_round"]
