"""What every agent sees at the start of a round: a compact view of the state, last
month's report, the team notebook (numbered, so the project manager can close items),
the questions for UBS with their answers, the research catalog and the supplier websites
to fetch. All deterministic (no LLM)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from ubs_agents.config import AgentConfig, Supplier
from ubs_agents.estimates import open_reserves
from ubs_agents.price_catalog import PriceCatalog
from ubs_agents.price_catalog import briefing_text as prices_text
from ubs_agents.research_catalog import ResearchCatalog
from ubs_agents.research_catalog import briefing_text as catalog_text
from ubs_agents.schemas import Notebook
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim import FactoryState
from ubs_sim.calendar import (
    campaign_of,
    campaign_window,
    delivery_round,
    ready_round,
    year_month,
)
from ubs_sim.engine import RoundReport
from ubs_sim.engine.shifts import campaign_end, legacy_rate_raw_t_per_h
from ubs_sim.enums import (
    LINE_STAGES,
    YEAR_ROUND_STAGES,
    CostCenter,
    FlowStage,
    LotStatus,
    UtilityKind,
)
from ubs_sim.models import UTILITY_UNITS
from ubs_sim.rules import (
    LEGACY_REMOVAL_DEADLINE,
    RULES,
    TOTAL_ROUNDS,
    raw_material_eur_per_t,
)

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
        f"- Raw seed is worth {_eur(raw_material_eur_per_t())} per ton (1,000,000 DKK). Seed "
        "not pelleted when the next campaign's seed starts to arrive (August) is written off "
        "at that value."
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


def report_summary(report: RoundReport | None) -> str:
    if report is None:
        return "## Last month\nNo round has been simulated yet."
    e = report.economics
    lines = [
        f"## Last month: round {report.round} ({month_name(report.round)}, year {report.year})",
        f"- Raw seed finished in pelleting (campaign measure): {report.campaign_tons_raw:,.0f} t; "
        f"raw arrived {report.raw_arrived_t:,.0f} t; raw waiting {report.raw_waiting_t:,.0f} t; "
        f"written off {report.raw_written_off_t:,.0f} t.",
        f"- Sold {e.tons_sold:,.0f} t ({e.units_sold:,.0f} units); cost per unit "
        f"{'-' if e.cost_per_unit_eur is None else f'EUR {e.cost_per_unit_eur:.2f}'}.",
        f"- Opex {_eur(e.opex_eur)}, capex {_eur(e.capex_eur)}, depreciation "
        f"{_eur(e.depreciation_eur)}, budget left {_eur(e.capex_budget_remaining_eur)}.",
        f"- Bottleneck: {report.bottleneck.value if report.bottleneck else 'none'}; "
        f"lots in germination hold: {report.lots_in_hold}; blocked hours: "
        f"{report.blocking_hours:,.0f}.",
        f"- Industry 4.5 met: {report.industry45_met}/7.",
    ]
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


# ---------------------------------------------------------------------- order deadlines

UTILITY_LEAD_MONTHS = (3, 6, 9, 12)  # lead times shown for supply units not ordered yet


def latest_order_round(need: int, lead_months: float, commissioning_months: float) -> int | None:
    """The last round to order so that the item is ready by round ``need``, if installation
    starts on delivery; None if no round from 1 is early enough."""
    for ordered in range(need, 0, -1):
        if ready_round(delivery_round(ordered, lead_months), commissioning_months) <= need:
            return ordered
    return None


def _slack(latest: int | None, now: int) -> str:
    if latest is None:
        return "no order round is early enough"
    left = latest - now
    if left < 0:
        return f"order by r{latest}: passed {-left} round(s) ago"
    return f"order by r{latest} (slack {left} round(s))"


def _step_needs(
    state: FactoryState, stage: FlowStage, campaigns: list[int]
) -> list[tuple[str, int]]:
    """(what, round) the new equipment of a step must be ready by: a campaign step by
    each coming campaign's first round; a year-round step by the round its legacy stops."""
    if stage in YEAR_ROUND_STAGES:
        step = next(s for s in state.process_steps if s.stage is stage)
        stops = step.legacy.removal_round if step.legacy else None
        stop = stops or LEGACY_REMOVAL_DEADLINE
        return [("legacy stops", max(stop, state.current_round))]
    return [(f"C{c} starts", campaign_window(c)[0]) for c in campaigns]


def deadlines_text(state: FactoryState) -> str:
    """Facts only: by when each step and each supply must be ordered, from lead time and
    commissioning (installation on delivery), and the rounds left until then."""
    r = state.current_round
    campaigns = [c for c in range(2, int(RULES.campaigns.value) + 1) if campaign_window(c)[0] > r]
    if not campaigns:
        return ""
    specs = {s.id: s for s in state.machine_catalog}
    lines = [
        "## Order deadlines (computed: lead time + commissioning, installation on delivery)",
        f"Now: round {r}. A campaign step must be ready by the campaign's first round; a "
        "year-round step by the round its legacy line stops. Slack: rounds left until the "
        "last order round.",
        "### Process steps",
    ]
    for stage in sorted(LINE_STAGES, key=lambda s: s.order):
        step = next(s for s in state.process_steps if s.stage is stage)
        needs = _step_needs(state, stage, campaigns)
        legacy = step.legacy.removal_round if step.legacy else None
        kind = "year-round" if stage in YEAR_ROUND_STAGES else "campaign"
        removal = f"legacy removed r{legacy}" if legacy else "legacy removal not scheduled"
        need_text = ", ".join(f"r{n} ({what})" for what, n in needs)
        parts = [f"- {stage.value} ({kind} step; {removal}): needed by {need_text}."]
        lines_by_id = {line.id for line in step.lines}
        ordered = [
            m for m in state.machines if m.ordered_round is not None and m.line_id in lines_by_id
        ]
        for m in ordered:
            ready = m.ready_round(specs[m.spec_id])
            first = needs[0][1]
            margin = (
                f"{first - ready} round(s) before r{first}"
                if ready is not None and ready <= first
                else f"{ready - first} round(s) after r{first}"
                if ready is not None
                else "not scheduled"
            )
            parts.append(f"  Ordered: {m.id} on {m.line_id}, ready r{ready} ({margin}).")
        empty = sorted(lines_by_id - {m.line_id for m in ordered})
        if empty:
            parts.append(f"  Lines without an ordered machine: {', '.join(empty)}.")
        stage_specs = [s for s in state.machine_catalog if s.stage is stage]
        if not stage_specs:
            parts.append("  No machine spec in the catalog: lead time unknown.")
        for spec in stage_specs:
            lead, comm = spec.lead_time_months.value, spec.commissioning_months.value
            by_need = "; ".join(
                f"for r{n}: {_slack(latest_order_round(n, lead, comm), r)}" for _, n in needs
            )
            parts.append(
                f"  Spec {spec.id} (lead {lead:g} + commissioning {comm:g} months): {by_need}."
            )
        lines += parts

    lines.append("### Supply (utility units)")
    comm = RULES.commissioning_months.value
    for kind in UtilityKind:
        unit = UTILITY_UNITS[kind]
        users = []
        for m in state.machines:
            spec = specs.get(m.spec_id)
            ready = m.ready_round(spec) if spec is not None else None
            if spec is not None and ready is not None and spec.utility_demand(kind) > 0:
                users.append((ready, m.id, spec.utility_demand(kind)))
        units = [u for u in state.utilities.units if u.kind is kind and u.ordered_round is not None]
        have = (
            ", ".join(
                f"{u.id} {u.capacity.value:,.0f} {unit} "
                f"ready r{state.utility_unit_ready_round(u.id)}"
                for u in units
            )
            or "none ordered"
        )
        if not users:
            lines.append(f"- {kind.value}: ordered units: {have}. No ordered machine needs it yet.")
            continue
        users.sort()
        need_text = ", ".join(f"{mid} {d:,.0f} {unit} from r{rr}" for rr, mid, d in users)
        short = [
            rr
            for rr, _, _ in users
            if state.utility_capacity(kind, rr) < state.utility_demand(kind, rr)
        ]
        line = f"- {kind.value}: ordered machines need {need_text}; ordered units: {have}."
        if short:
            first = short[0]
            gap = state.utility_demand(kind, first) - state.utility_capacity(kind, first)
            table = ", ".join(
                f"lead {lead} months: {_slack(latest_order_round(first, lead, comm), r)}"
                for lead in UTILITY_LEAD_MONTHS
            )
            line += (
                f" Short by {gap:,.0f} {unit} from r{first}. For a unit ready by r{first} "
                f"(commissioning {comm:g} months): {table}."
            )
        else:
            line += " Covered."
        lines.append(line)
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
    parts = [state_summary(state, reserve_shares), deadlines_text(state), report_summary(report)]
    max_facts = config.limits.notebook_max_facts if config else 10
    parts += [facts_text(notebook, max_facts), notebook_text(notebook)]
    parts = [p for p in parts if p]
    if questions is not None:
        parts.append(ubs_text(questions))
    if prices is not None:
        parts.append(prices_text(prices, questions))
    if catalog is not None:
        entries = config.limits.catalog_briefing_entries if config else 30
        figures = config.limits.catalog_briefing_figures if config else 10
        parts.append(catalog_text(catalog, state, entries, figures))
    if suppliers:
        parts.append(suppliers_text(suppliers))
    return "\n\n".join(parts)
