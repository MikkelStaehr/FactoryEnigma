"""Order deadlines, computed from lead time and commissioning (installation on delivery).

Facts for the briefing and the controller's review: when a step's new equipment or a
supply unit is needed, the last round to order it, and the rounds left until then.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ubs_sim import FactoryState
from ubs_sim.calendar import campaign_window, delivery_round, ready_round
from ubs_sim.enums import LINE_STAGES, YEAR_ROUND_STAGES, FlowStage, UtilityKind
from ubs_sim.models import UTILITY_UNITS, MachineSpec
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, RULES

UTILITY_LEAD_MONTHS = (3, 6, 9, 12)  # lead times shown for supply units not ordered yet


def latest_order_round(need: int, lead_months: float, commissioning_months: float) -> int | None:
    """The last round to order so that the item is ready by round ``need``, if installation
    starts on delivery; None if no round from 1 is early enough."""
    for ordered in range(need, 0, -1):
        if ready_round(delivery_round(ordered, lead_months), commissioning_months) <= need:
            return ordered
    return None


def slack_text(latest: int | None, now: int) -> str:
    if latest is None:
        return "no order round is early enough"
    left = latest - now
    if left < 0:
        return f"order by r{latest}: passed {-left} round(s) ago"
    return f"order by r{latest} (slack {left} round(s))"


def step_needs(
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
    for stage in sorted({s.stage for s in state.process_steps}, key=state.flow_position):
        step = next(s for s in state.process_steps if s.stage is stage)
        needs = step_needs(state, stage, campaigns)
        legacy = step.legacy.removal_round if step.legacy else None
        kind = "year-round" if stage in YEAR_ROUND_STAGES else "campaign"
        if step.legacy is None:
            removal = "added step, no legacy"
        else:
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
                f"for r{n}: {slack_text(latest_order_round(n, lead, comm), r)}" for _, n in needs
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
                f"lead {lead} months: {slack_text(latest_order_round(first, lead, comm), r)}"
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


def coming_campaigns(state: FactoryState) -> list[int]:
    """The campaigns from 2 on that have not started yet."""
    r = state.current_round
    return [c for c in range(2, int(RULES.campaigns.value) + 1) if campaign_window(c)[0] > r]


@dataclass
class Deadline:
    """When an order is needed, the last round to order it, and the rounds left."""

    need_round: int
    need_what: str  # e.g. "C2 starts"
    latest: int | None  # last order round; None if no round is early enough
    ready_if_now: int  # the round it is ready if ordered this round
    now: int

    @property
    def slack(self) -> int:
        """Rounds left until the last order round (negative: passed; no round early
        enough counts as the rounds it is late if ordered now)."""
        if self.latest is None:
            return self.need_round - self.ready_if_now
        return self.latest - self.now

    def text(self) -> str:
        return (
            f"needed by r{self.need_round} ({self.need_what}); last order round "
            f"{'r' + str(self.latest) if self.latest else 'none'}; slack {self.slack} "
            f"round(s); ordered now, ready r{self.ready_if_now}"
        )


def _deadline(state: FactoryState, need: tuple[str, int], lead: float, comm: float) -> Deadline:
    what, need_round = need
    r = state.current_round
    return Deadline(
        need_round,
        what,
        latest_order_round(need_round, lead, comm),
        ready_round(delivery_round(r, lead), comm),
        r,
    )


def _first_shortfall(state: FactoryState, kind: UtilityKind) -> int | None:
    specs = {s.id: s for s in state.machine_catalog}
    rounds = sorted(
        ready
        for m in state.machines
        if (spec := specs.get(m.spec_id)) is not None
        and spec.utility_demand(kind) > 0
        and (ready := m.ready_round(spec)) is not None
    )
    return next(
        (x for x in rounds if state.utility_capacity(kind, x) < state.utility_demand(kind, x)),
        None,
    )


def item_deadline(
    state: FactoryState, decision: Any, specs: dict[str, MachineSpec]
) -> Deadline | None:
    """The deadline of an order in a decision list (None for other decisions, or after
    the last campaign has started). ``specs`` includes specs added in the same list."""
    campaigns = coming_campaigns(state)
    if not campaigns:
        return None
    start = (f"C{campaigns[0]} starts", campaign_window(campaigns[0])[0])
    action = decision.action
    if action == "order_machine":
        spec = specs.get(decision.spec_id)
        if spec is None:
            return None
        need = (
            step_needs(state, spec.stage, campaigns)[0]
            if spec.stage is not None and spec.stage in LINE_STAGES
            else start
        )
        return _deadline(state, need, spec.lead_time_months.value, spec.commissioning_months.value)
    if action == "order_utility_unit":
        unit = decision.unit
        first = _first_shortfall(state, unit.kind)
        need = (f"{unit.kind.value} needed by ordered machines", first)
        if first is None or first > start[1]:
            need = start
        lead, comm = unit.lead_time_months.value, unit.commissioning_months.value
        return _deadline(state, need, lead, comm)
    if action == "add_buffer" and decision.buffer.lead_time_months is not None:
        return _deadline(state, start, decision.buffer.lead_time_months.value, 0)
    if action == "add_building" and decision.building.construction_months is not None:
        return _deadline(state, start, decision.building.construction_months.value, 0)
    return None
