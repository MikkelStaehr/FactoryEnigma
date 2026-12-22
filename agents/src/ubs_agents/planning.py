"""Planning checks for the briefing: facts computed from the state, no advice.

In the style of the order deadlines (``deadlines.py``), with when each item is needed,
the last round to order and the slack:

* tested steps whose new equipment starts without a buffer for the germination hold
  after them (SPEC.md#flow-and-buffers: the step then blocks);
* ordered equipment that starts without the supply it needs (it waits for utilities);
* Industry 4.5 requirements the ordered equipment covers only in part, and the steps and
  lines it does not cover (SPEC.md#industry-45-evaluation).
"""

from __future__ import annotations

from ubs_agents.deadlines import (
    UTILITY_LEAD_MONTHS,
    coming_campaigns,
    latest_order_round,
    slack_text,
    step_needs,
)
from ubs_sim import FactoryState
from ubs_sim.enums import FlowStage, I45Requirement, MachineCategory, MachineStatus, UtilityKind
from ubs_sim.models import UTILITY_UNITS, Buffer, MachineSpec
from ubs_sim.rules import RULES

BUFFER_LEAD_MONTHS = (2, 3, 4)  # lead times shown when no buffer gives one yet
PER_STEP = (
    I45Requirement.NO_MANUAL_ENTRY,
    I45Requirement.LOT_TRACEABILITY,
    I45Requirement.INLINE_QUALITY,
    I45Requirement.ENERGY_PER_TON,
)


def _specs(state: FactoryState) -> dict[str, MachineSpec]:
    return {s.id: s for s in state.machine_catalog}


def _ordered_on(state: FactoryState, stage: FlowStage) -> list[tuple[str, str, int]]:
    """(machine, line, ready round) of the ordered process machines on a step's lines."""
    specs = _specs(state)
    step = next(s for s in state.process_steps if s.stage is stage)
    lines = {line.id for line in step.lines}
    out = []
    for m in state.machines:
        spec = specs.get(m.spec_id)
        if m.line_id not in lines or spec is None or spec.category is not MachineCategory.PROCESS:
            continue
        ready = m.ready_round(spec)
        if m.ordered_round is not None and ready is not None:
            out.append((m.id, m.line_id, ready))
    return out


def new_start(state: FactoryState, stage: FlowStage) -> int | None:
    """The first round the step runs on new equipment: its first ordered process machine
    is ready, and its legacy line (if any) has stopped."""
    ordered = _ordered_on(state, stage)
    if not ordered:
        return None
    first = min(ready for _, _, ready in ordered)
    step = next(s for s in state.process_steps if s.stage is stage)
    removal = step.legacy.removal_round if step.legacy else None
    return max(first, removal) if removal else first


def _next_steps(state: FactoryState, stage: FlowStage) -> set[FlowStage]:
    """The step a lot goes to after ``stage`` (and the one after steeping, which lots
    that need no steeping skip)."""
    order = sorted((s.stage for s in state.process_steps), key=state.flow_position)
    after = [s for s in order if state.flow_position(s) > state.flow_position(stage)]
    nxt = set(after[:1])
    if after and after[0] is FlowStage.STEEPING and len(after) > 1:
        nxt.add(after[1])
    return nxt


def hold_buffers(state: FactoryState, stage: FlowStage) -> list[Buffer]:
    """The buffers lots can wait in after ``stage``."""
    nxt = _next_steps(state, stage)
    return [
        b
        for b in state.buffers
        if b.from_stage is stage or (b.from_stage is None and b.to_stage in nxt)
    ]


def _order_table(need: int, leads: list[float], commissioning: float, now: int) -> str:
    return "; ".join(
        f"lead {lead:g} months: {slack_text(latest_order_round(need, lead, commissioning), now)}"
        for lead in leads
    )


def holds_text(state: FactoryState) -> list[str]:
    r = state.current_round
    known = sorted(
        {b.lead_time_months.value for b in state.buffers if b.lead_time_months is not None}
    )
    leads = known[:3] or list(BUFFER_LEAD_MONTHS)
    lines = []
    for hold in state.germination_holds:
        # An added step right after the tested step is tested instead (SPEC.md#process-flow)
        stage = next(
            (s.stage for s in state.process_steps if s.after is hold.after_stage and s.lines),
            hold.after_stage,
        )
        start = new_start(state, stage)
        if start is None:
            continue
        ready = [(b.id, state.buffer_ready_round(b)) for b in hold_buffers(state, stage)]
        if any(br is not None and br <= start for _, br in ready):
            continue
        machines = ", ".join(f"{m} ready r{rr}" for m, _, rr in _ordered_on(state, stage))
        have = (
            ", ".join(
                f"{bid} ready r{br}" if br is not None else f"{bid} (zone not ready)"
                for bid, br in ready
            )
            or "none ordered"
        )
        lines.append(
            f"- {stage.value} (germination hold {hold.hold_days.value:g} days after it): runs "
            f"on new equipment from r{start} ({machines}). Buffers for the hold: {have}. "
            f"Needed by r{start}. A buffer ordered with {_order_table(start, leads, 0, r)}."
        )
    return lines


def supply_text(state: FactoryState) -> list[str]:
    r = state.current_round
    specs = _specs(state)
    comm = RULES.commissioning_months.value
    short: dict[UtilityKind, list[tuple[int, str]]] = {}
    for m in state.machines:
        spec = specs.get(m.spec_id)
        ready = m.ready_round(spec) if spec is not None else None
        if spec is None or ready is None or m.ordered_round is None:
            continue
        when = max(ready, r)
        if ready < r and state.machine_status(m) is not MachineStatus.WAITING_FOR_UTILITIES:
            continue
        for kind in state.utility_shortfalls(when).get(m.id, []):
            short.setdefault(kind, []).append((when, m.id))
    lines = []
    for kind, items in sorted(short.items(), key=lambda kv: kv[0].value):
        items.sort()
        first = items[0][0]
        gap = state.utility_demand(kind, first) - state.utility_capacity(kind, first)
        machines = ", ".join(f"{mid} (r{when})" for when, mid in items)
        lines.append(
            f"- {kind.value}: ordered equipment that starts without it: {machines}. Short by "
            f"{gap:,.0f} {UTILITY_UNITS[kind]} at r{first}. Needed by r{first}. A unit ready "
            f"by r{first} (commissioning {comm:g} months) ordered with "
            f"{_order_table(first, list(UTILITY_LEAD_MONTHS), comm, r)}."
        )
    return lines


def _best_spec(state: FactoryState, requirement: I45Requirement) -> MachineSpec | None:
    """The quickest spec in the catalog that adds the requirement next to the process
    machines (a sensor, gateway, kit or system)."""
    options = [
        s
        for s in state.machine_catalog
        if requirement in s.industry45
        and s.category not in (MachineCategory.PROCESS, MachineCategory.LAB_INSTRUMENT)
    ]
    return min(
        options,
        key=lambda s: s.lead_time_months.value + s.commissioning_months.value,
        default=None,
    )


def _lead_text(state: FactoryState, requirement: I45Requirement, needs: list[int]) -> str:
    spec = _best_spec(state, requirement)
    if spec is None:
        return f"No spec in the catalog adds {requirement.value}: lead time unknown."
    lead, comm = spec.lead_time_months.value, spec.commissioning_months.value
    r = state.current_round
    by = "; ".join(
        f"for r{n}: {slack_text(latest_order_round(n, lead, comm), r)}" for n in sorted(set(needs))
    )
    return f"Spec {spec.id} (lead {lead:g} + commissioning {comm:g} months): {by}."


def industry45_text(state: FactoryState, campaigns: list[int]) -> list[str]:
    specs = _specs(state)
    steps = {
        s.stage: s
        for s in sorted(state.process_steps, key=lambda s: state.flow_position(s.stage))
        if _ordered_on(state, s.stage)
    }
    if not steps:
        return []
    ordered = [m for m in state.machines if m.ordered_round is not None and m.spec_id in specs]
    need = {stage: step_needs(state, stage, campaigns)[0][1] for stage in steps}
    lines = []
    for req in PER_STEP:
        missing = []
        for stage, step in steps.items():
            lines_ids = {line.id for line in step.lines}
            has = {
                m.line_id
                for m in ordered
                if m.line_id in lines_ids and req in specs[m.spec_id].industry45
            }
            if not has:
                missing.append((stage, sorted(lines_ids)))
        if not missing:
            continue
        covered = len(steps) - len(missing)
        status = f"partly ({covered} of {len(steps)} steps)" if covered else "not covered"
        where = "; ".join(f"{stage.value} ({', '.join(ids)})" for stage, ids in missing)
        needs = [need[stage] for stage, _ in missing]
        lines.append(
            f"- {req.value} (per step): {status}. Not covered on: {where}. Needed by "
            + ", ".join(f"r{n}" for n in sorted(set(needs)))
            + f". {_lead_text(state, req, needs)}"
        )
    critical = [m.id for m in ordered if specs[m.spec_id].critical]
    no_data = [
        m.id
        for m in ordered
        if specs[m.spec_id].critical
        and I45Requirement.MACHINE_DATA not in specs[m.spec_id].industry45
    ]
    if no_data:
        lines.append(
            f"- machine_data (critical machines): {len(critical) - len(no_data)} of "
            f"{len(critical)} deliver data automatically. Without it by their spec: "
            f"{', '.join(no_data)} (equipment next to them does not count)."
        )
    process = [m for m in ordered if specs[m.spec_id].category is MachineCategory.PROCESS]
    monitored = {
        m.id
        for m in process
        if I45Requirement.PREDICTIVE_MAINTENANCE in specs[m.spec_id].industry45
    } | {
        m.monitors
        for m in ordered
        if m.monitors and I45Requirement.PREDICTIVE_MAINTENANCE in specs[m.spec_id].industry45
    }
    bare = [m for m in process if m.id not in monitored]
    if bare:
        status = (
            f"partly ({len(process) - len(bare)} of {len(process)} process machines)"
            if len(bare) < len(process)
            else "not covered"
        )
        stage_of = {line.id: s.stage for s in state.process_steps for line in s.lines}
        needs = [need.get(stage_of.get(m.line_id), min(need.values())) for m in bare]
        lines.append(
            f"- predictive_maintenance (process machines, by spec or a kit that monitors "
            f"them): {status}. Not covered: {', '.join(m.id for m in bare)}. Needed by "
            + ", ".join(f"r{n}" for n in sorted(set(needs)))
            + f". {_lead_text(state, I45Requirement.PREDICTIVE_MAINTENANCE, needs)}"
        )
    if not any(I45Requirement.ERP_TO_LINE in specs[m.spec_id].industry45 for m in ordered):
        first = min(need.values())
        lines.append(
            f"- erp_to_line (the whole plant): no ordered machine or system brings ERP "
            f"orders to the lines. Needed by r{first}. "
            f"{_lead_text(state, I45Requirement.ERP_TO_LINE, [first])}"
        )
    return lines


def planning_text(state: FactoryState) -> str:
    """Facts only: holds without a buffer, equipment without supply, Industry 4.5 covered
    in part; each with when it is needed, the last order round and the slack."""
    campaigns = coming_campaigns(state)
    if not campaigns:
        return ""
    sections = [
        ("### Germination holds without a buffer", holds_text(state)),
        ("### Ordered equipment without supply", supply_text(state)),
        (
            "### Industry 4.5 covered in part by the ordered equipment",
            industry45_text(state, campaigns),
        ),
    ]
    found = [(title, lines) for title, lines in sections if lines]
    if not found:
        return ""
    out = [
        "## Planning checks (computed from the state: facts, not advice)",
        f"Now: round {state.current_round}. Needed by: the round the item must be ready. "
        "Slack: rounds left until the last order round.",
    ]
    for title, lines in found:
        out += [title, *lines]
    return "\n".join(out)
