"""One month of material flow, simulated with SimPy (SPEC.md#simulation).

Time inside the month is in hours from the first day at 00:00. Lots are mutated in
place on the state handed in; the runner validates the state afterwards.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import simpy

from ubs_sim.calendar import campaign_of, year_month
from ubs_sim.engine.coverage import I45Coverage, coverage
from ubs_sim.engine.report import SimEvent
from ubs_sim.engine.shifts import (
    EPS,
    Schedule,
    campaign_end,
    legacy_rate_raw_t_per_h,
    round_bounds,
    working_schedule,
)
from ubs_sim.enums import (
    LINE_STAGES,
    LOCKED_STAGES,
    FlowStage,
    I45Requirement,
    LotStatus,
    MachineCategory,
    MachineStatus,
    Origin,
)
from ubs_sim.models import (
    FactoryState,
    GerminationHold,
    Lot,
    Machine,
    MachineSpec,
    SimParams,
    TestResult,
)
from ubs_sim.rules import RULES

INF = float("inf")
_CAPACITY_TOLERANCE_T = 1e-6

AVAILABLE = (LotStatus.QUEUED, LotStatus.STORED)
DONE = (LotStatus.SHIPPED, LotStatus.REJECTED, LotStatus.WRITTEN_OFF)

# The storage stage sits between pelleting and coating.
_FROM_ALIAS = {FlowStage.STORAGE: FlowStage.PELLETING}
_TO_ALIAS = {FlowStage.STORAGE: FlowStage.COATING}


class _Sink:
    """Output of palletizing: shipped and sold."""


SINK = _Sink()


Positions = Mapping[FlowStage, float]


def _pos(stage: FlowStage, positions: Positions | None) -> float:
    return positions[stage] if positions is not None else float(stage.order)


def positions_of(state: FactoryState) -> dict[FlowStage, float]:
    """Each stage's place in the flow: an added step stands just after its place."""
    return {stage: state.flow_position(stage) for stage in FlowStage}


def active_route(state: FactoryState, equipment: dict[FlowStage, str]) -> list[FlowStage]:
    """The process steps lots go through this round, in flow order: the locked steps,
    and each added step from the round one of its lines runs (until then lots bypass
    it)."""
    stages = {step.stage for step in state.process_steps}
    return sorted(
        (s for s in stages if s in LOCKED_STAGES or equipment.get(s) == "new"),
        key=state.flow_position,
    )


def next_on_route(
    route: list[FlowStage], lot: Lot, positions: Positions | None = None
) -> FlowStage | None:
    """The process step a lot goes to next (None after the last one). Steeping only for
    lots that need it."""
    here = _pos(lot.stage, positions)
    for stage in route:
        if _pos(stage, positions) <= here:
            continue
        if stage is FlowStage.STEEPING and not lot.needs_steeping:
            continue
        return stage
    return None


def feeds(
    route: list[FlowStage], src: FlowStage, dst: FlowStage, positions: Positions | None = None
) -> bool:
    """Whether a lot that completed ``src`` can go to ``dst`` next (steeping between
    them can be skipped)."""
    a, b = _pos(src, positions), _pos(dst, positions)
    if a >= b:
        return False
    between = [s for s in route if a < _pos(s, positions) < b]
    return all(s is FlowStage.STEEPING for s in between)


def mttr_h(spec: MachineSpec, params: SimParams) -> float:
    """Mean repair time of a machine (SPEC.md#random-events)."""
    return (spec.mttr_h or params.default_mttr_h).value


def mtbf_h(spec: MachineSpec, stage: FlowStage, params: SimParams) -> float:
    """Running hours between a machine's unplanned stops: its spec's, else the step's
    default (SPEC.md#random-events)."""
    return spec.mtbf_h.value if spec.mtbf_h is not None else params.default_mtbf(stage)


def rest_availability(
    spec: MachineSpec, stage: FlowStage, params: SimParams, erp: bool = False
) -> float:
    """The part of a machine's OEE availability that breakdowns do not take (changeovers,
    cleanouts): a fixed factor on its rate, at most 1 (SPEC.md#machines). With ERP to the
    lines, changeovers lose less (SPEC.md#industry-45-effects). Breakdowns count without
    predictive maintenance: a monitored machine gains what they no longer take."""
    whole = spec.oee.availability.value if spec.oee else params.default_availability.value
    mtbf = mtbf_h(spec, stage, params)
    breakdowns = mtbf / (mtbf + mttr_h(spec, params))
    rest = min(1.0, whole / breakdowns)
    if erp:
        rest = 1 - (1 - rest) * (1 - params.industry45_effects.erp_changeover_cut.value)
    return rest


def line_rate(spec: MachineSpec, stage: FlowStage, params: SimParams, erp: bool = False) -> float:
    """A process machine's rate in t/h of input mass: nominal capacity x OEE performance
    x quality x the rest of its availability (SPEC.md#machines)."""
    factor = spec.oee.performance.value * spec.oee.quality.value if spec.oee else 1.0
    return spec.capacity_t_per_h.value * factor * rest_availability(spec, stage, params, erp)


@dataclass(eq=False)
class BufferNode:
    """A designed buffer, or the implicit store after a stage.

    Implicit stores hold lots with ``location_id`` None: today's (unlimited) storage
    while a step runs on legacy, a one-lot hand-over for direct coupling, or the raw
    intake where arrivals wait when no raw buffer has room. The first step takes from the
    raw intake whether it runs on legacy or on new lines (SPEC.md#raw-material-arrivals).
    """

    key: str
    buffer_id: str | None
    upstream: FlowStage | None
    downstream: FlowStage | None
    capacity_t: float = INF
    accepts: bool = True
    handover: bool = False
    lots: list[Lot] = field(default_factory=list)
    level: float = 0.0
    max_level: float = 0.0
    _area: float = 0.0
    _last: float = 0.0

    @property
    def designed(self) -> bool:
        return self.buffer_id is not None

    def routes(self, src: FlowStage, dst: FlowStage) -> bool:
        return (self.upstream is None or self.upstream is src) and (
            self.downstream is None or self.downstream is dst
        )

    def fits(self, lot: Lot) -> bool:
        if not self.accepts:
            return False
        if self.handover:
            return not self.lots
        return self.level + lot.tons <= self.capacity_t + _CAPACITY_TOLERANCE_T

    def free_t(self) -> float:
        return self.capacity_t - self.level

    def _account(self, now: float) -> None:
        self._area += self.level * (now - self._last)
        self._last = now

    def add(self, lot: Lot, now: float) -> None:
        self._account(now)
        self.lots.append(lot)
        self.level += lot.tons
        self.max_level = max(self.max_level, self.level)

    def remove(self, lot: Lot, now: float) -> None:
        self._account(now)
        # Identity, not ==: pydantic compares models field by field.
        index = next(i for i, x in enumerate(self.lots) if x is lot)
        del self.lots[index]
        self.level -= lot.tons

    def average(self, hours: float) -> float:
        self._account(hours)
        return self._area / hours if hours > 0 else 0.0


@dataclass(eq=False)
class LineRunner:
    """A running line (or the legacy black box) of one process step."""

    key: str
    stage: FlowStage
    line_id: str | None  # None for legacy
    legacy: bool
    rate: float  # new: t/h of input mass; legacy: raw t/h
    schedule: Schedule
    process_machines: list[tuple[Machine, MachineSpec]]
    machines: list[tuple[Machine, MachineSpec]]  # all operational machines on the line
    rng: random.Random
    operators: int = 0
    # What the line does to a lot (SPEC.md#lot-quality)
    mass_yield: float = 1.0
    seed_reject: float = 0.0
    waste_removal: float = 0.0
    germination_pts: float = 0.0
    loss_cut: float = 0.0  # share of the process loss inline quality saves
    current: Lot | None = None
    down_until_h: float = 0.0
    busy_h: float = 0.0
    blocked_h: float = 0.0
    starved_h: float = 0.0
    down_h: float = 0.0
    blocked_since: float | None = None
    down_since: float | None = None
    lots_done: int = 0
    tons_in: float = 0.0
    tons_out: float = 0.0
    raw_out: float = 0.0  # harvested raw t of the lots through the step


@dataclass
class MonthResult:
    round_: int
    t0: datetime
    hours: float
    campaign: int | None
    equipment: dict[FlowStage, str]
    lines: dict[FlowStage, list[LineRunner]]
    nodes: list[BufferNode]
    events: list[SimEvent]
    raw_arrived_t: float
    campaign_tons_raw: float  # harvested raw t that finished pelleting in the window
    sold_t: float
    sold_germination: list[tuple[float, float]] = field(default_factory=list)  # (t, %)
    sold_materials_eur: float = 0.0  # the materials the lots sold had put into them
    # Raw seed bought: the lots that entered their first process step
    # (SPEC.md#raw-material-purchases)
    raw_purchased_eur: float = 0.0
    # Yield to pelleting: seed mass into pelleting and the harvested raw t it came from
    pelleting_seed_t: float = 0.0
    pelleting_intake_t: float = 0.0
    # (campaign, step) -> [lots, raw t, purchase EUR] of good seed lost in a step
    # (process loss, in harvested-ton equivalents, and what it was bought for)
    sorted_out: dict[tuple[int | None, FlowStage], list[float]] = field(default_factory=dict)
    below_minimum: list[Lot] = field(default_factory=list)  # written off, not sold
    # Industry 4.5 (SPEC.md#industry-45-effects): where it was covered, the good seed
    # inline quality kept per step [t, its raw price EUR], lots released early per step
    coverage: I45Coverage = field(default_factory=I45Coverage)
    seed_kept: dict[FlowStage, list[float]] = field(default_factory=dict)
    early_releases: dict[FlowStage, int] = field(default_factory=dict)


class MonthSim:
    """Simulates the round ``state.current_round`` of ``state``."""

    def __init__(self, state: FactoryState, seed: int) -> None:
        self.state = state
        self.round = state.current_round
        self.params = state.sim_params
        self.seed = seed
        self.t0, self.hours = round_bounds(state.start_date, self.round)
        self.env = simpy.Environment()
        self.events: list[SimEvent] = []
        self.raw_arrived_t = 0.0
        self.campaign_tons_raw = 0.0
        self.sold_t = 0.0
        self.sold_germination: list[tuple[float, float]] = []
        self.sold_materials_eur = 0.0
        self.raw_purchased_eur = 0.0
        self.pelleting_seed_t = 0.0
        self.pelleting_intake_t = 0.0
        self.sorted_out: dict[tuple[int | None, FlowStage], list[float]] = defaultdict(
            lambda: [0.0, 0.0, 0.0]
        )
        self.below_minimum: list[Lot] = []
        self.holds = {h.after_stage: h for h in state.germination_holds}
        self.campaign = campaign_of(self.round)
        self.cutoff_h = INF
        if self.campaign is not None:
            end = campaign_end(state.start_date, self.campaign)
            cutoff = end - timedelta(days=state.intake_cutoff_days(self.campaign))
            self.cutoff_h = (cutoff - self.t0).total_seconds() / 3600
        self._seq = 0
        self._ready_seq: dict[str, int] = {}
        self._stage_events = {s: self.env.event() for s in LINE_STAGES}
        self._space_event = self.env.event()
        self._warned: set[FlowStage] = set()
        self.orphans: dict[FlowStage, list[Lot]] = defaultdict(list)
        self._node_of: dict[str, BufferNode] = {}  # lot id -> node it waits in
        self.coverage = coverage(state, self.round)
        self.seed_kept: dict[FlowStage, list[float]] = defaultdict(lambda: [0.0, 0.0])
        self.early_releases: dict[FlowStage, int] = defaultdict(int)
        self._build_lines()
        self.positions = positions_of(state)
        self.route = active_route(state, self.equipment)
        self.first = self.route[0]
        # An added step that runs stands before the germination test of the step it
        # follows: the lot is tested after it instead (SPEC.md#process-flow).
        self.anchor = {
            step.stage: step.after
            for step in state.process_steps
            if step.after is not None and step.stage in self.route
        }
        moved = {anchor for anchor in self.anchor.values()}
        self.held_after = {s for s in self.holds if s not in moved} | {
            stage for stage, anchor in self.anchor.items() if anchor in self.holds
        }
        self._build_nodes()
        self._place_existing_lots()

    # ------------------------------------------------------------------ setup

    def _rng(self, name: str) -> random.Random:
        return random.Random(f"{self.seed}:{self.round}:{name}")

    def _mttr(self, machine: Machine, spec: MachineSpec) -> float:
        hours = mttr_h(spec, self.params)
        if machine.id in self.coverage.monitored:
            hours *= self.params.industry45_effects.predictive_mttr_factor.value
        return hours

    def _mtbf(self, machine: Machine, spec: MachineSpec, stage: FlowStage) -> float:
        hours = mtbf_h(spec, stage, self.params)
        if machine.id in self.coverage.monitored:
            hours *= self.params.industry45_effects.predictive_mtbf_factor.value
        return hours

    def _build_lines(self) -> None:
        state, r = self.state, self.round
        specs = {s.id: s for s in state.machine_catalog}
        self.equipment: dict[FlowStage, str] = {}
        self.lines: dict[FlowStage, list[LineRunner]] = {}
        for step in state.process_steps:
            stage = step.stage
            base = working_schedule(stage, r, state.start_date, self.params)
            if step.legacy is not None and step.legacy.operational_in(r):
                rate = legacy_rate_raw_t_per_h(stage, step.legacy, state.start_date, self.params)
                legacy_loss = self.params.seed_loss(stage, legacy=True)
                self.equipment[stage] = "legacy"
                self.lines[stage] = [
                    LineRunner(
                        key=f"legacy:{stage.value}",
                        stage=stage,
                        line_id=None,
                        legacy=True,
                        rate=rate,
                        schedule=base,
                        process_machines=[],
                        machines=[],
                        rng=self._rng(f"line:legacy:{stage.value}"),
                        operators=round(step.legacy.operators_per_shift.value),
                        mass_yield=self.params.line_yield(stage, legacy_loss),
                        seed_reject=legacy_loss,
                        waste_removal=self.params.stage_waste_removal(stage),
                    )
                ]
                continue
            runners: list[LineRunner] = []
            fx = self.params.industry45_effects
            covered = self.coverage.covers(stage, I45Requirement.INLINE_QUALITY)
            cut = fx.inline_quality_loss_cut.value if covered else 0.0
            for line in step.lines:
                on_line = [m for m in state.machines if m.line_id == line.id]
                process = [
                    m for m in on_line if specs[m.spec_id].category is MachineCategory.PROCESS
                ]
                if not process or any(
                    state.machine_status(m, r) is not MachineStatus.OPERATIONAL for m in process
                ):
                    continue
                erp = self.coverage.erp
                rates = [line_rate(specs[m.spec_id], stage, self.params, erp) for m in process]
                operators = line.operators_per_shift or self.params.operators_per_line_per_shift
                runner = LineRunner(
                    key=line.id,
                    stage=stage,
                    line_id=line.id,
                    legacy=False,
                    rate=min(rates),
                    schedule=base,
                    process_machines=[(m, specs[m.spec_id]) for m in process],
                    machines=[
                        (m, specs[m.spec_id])
                        for m in on_line
                        if state.machine_status(m, r) is MachineStatus.OPERATIONAL
                    ],
                    rng=self._rng(f"line:{line.id}"),
                    operators=round(operators.value),
                    **self._line_effects(stage, [specs[m.spec_id] for m in process]),
                    loss_cut=cut,
                )
                downs = [
                    (m.down_until - self.t0).total_seconds() / 3600
                    for m in process
                    if m.down_until is not None
                ]
                runner.down_until_h = max([0.0, *downs])
                if cut:  # inline quality: the line loses less good seed
                    self._cut_loss(runner, cut)
                runners.append(runner)
            self.equipment[stage] = "new" if runners else "none"
            self.lines[stage] = runners
            if runners:
                self._apply_sickness(stage, runners, base)

    def _cut_loss(self, runner: LineRunner, cut: float) -> None:
        """Inline quality: the line's process loss falls by ``cut``; where the raw material
        sets an inherent yield, the mass it keeps rises with the seed it keeps."""
        runner.seed_reject *= 1 - cut
        if self.params.inherent_yield(runner.stage) is not None:
            runner.mass_yield = self.params.line_yield(runner.stage, runner.seed_reject)

    def _line_effects(self, stage: FlowStage, specs: list[MachineSpec]) -> dict[str, float]:
        """What a line's process machines do to a lot. Yields multiply and effects add up
        over the machines that give a figure; without any figure the step's default.

        Where the raw material sets an inherent yield (cleaning, grinding), the mass the
        line keeps is that yield times the good seed it keeps; its machines' mass_yield
        does not apply there, and without a seed_reject_share the new lines' default
        process loss does (SPEC.md#lot-quality).
        """
        yields = [s.mass_yield.value for s in specs if s.mass_yield is not None]
        rejects = [s.seed_reject_share.value for s in specs if s.seed_reject_share is not None]
        removal = [s.waste_removal_share.value for s in specs if s.waste_removal_share is not None]
        gains = [s.germination_effect_pts.value for s in specs if s.germination_effect_pts]
        mass_yield = 1.0
        for y in yields:
            mass_yield *= y
        kept_seed = 1.0
        for r in rejects:
            kept_seed *= 1 - r
        kept_waste = 1.0
        for w in removal:
            kept_waste *= 1 - w
        if self.params.inherent_yield(stage) is not None:
            loss = 1 - kept_seed if rejects else self.params.seed_loss(stage, legacy=False)
            return {
                "mass_yield": self.params.line_yield(stage, loss),
                "seed_reject": loss,
                "waste_removal": 1 - kept_waste
                if removal
                else self.params.stage_waste_removal(stage),
                "germination_pts": sum(gains),
            }
        return {
            "mass_yield": mass_yield if yields else self.params.stage_yield(stage),
            "seed_reject": 1 - kept_seed,
            "waste_removal": 1 - kept_waste if removal else self.params.stage_waste_removal(stage),
            "germination_pts": sum(gains),
        }

    def _apply_sickness(self, stage: FlowStage, runners: list[LineRunner], base: Schedule) -> None:
        """Daily absence: uncovered absences leave lines unstaffed for the day."""
        p = self.params.sickness_absence_rate.value
        if p <= 0 or base.total <= 0:
            return
        relief = round(self.params.relief_operators_per_step.value)
        operators = [runner.operators for runner in runners]
        required = sum(operators) + relief
        rng = self._rng(f"sickness:{stage.value}")
        lost = 0
        for day in range(int(self.hours // 24)):
            start, end = day * 24.0, day * 24.0 + 24
            if base.overlap(start, end) <= 0:
                continue
            absent = sum(1 for _ in range(required) if rng.random() < p)
            uncovered = max(0, absent - relief)
            if uncovered == 0:
                continue
            present = sum(operators) - uncovered
            used = 0
            for runner, n in zip(runners, operators, strict=True):
                if used + n <= present:
                    used += n
                    continue
                runner.schedule = runner.schedule.without(start, end)
                lost += 1
        if lost:
            self.events.append(
                SimEvent(
                    kind="sickness",
                    at=None,
                    subject=stage.value,
                    detail=f"{lost} line-day(s) without enough operators",
                )
            )

    def _build_nodes(self) -> None:
        state, r = self.state, self.round
        self.designed: list[BufferNode] = []
        for b in state.buffers:
            ready = state.buffer_ready_round(b)
            if ready is None or ready > r:
                continue
            self.designed.append(
                BufferNode(
                    key=b.id,
                    buffer_id=b.id,
                    upstream=_FROM_ALIAS.get(b.from_stage, b.from_stage) if b.from_stage else None,
                    downstream=_TO_ALIAS.get(b.to_stage, b.to_stage) if b.to_stage else None,
                    capacity_t=b.capacity_t.value,
                )
            )
        self.implicit: dict[FlowStage, BufferNode] = {}
        for stage in (FlowStage.RAW_RECEIPT, *sorted(self.equipment, key=lambda s: s.order)):
            if stage is FlowStage.PALLETIZING:
                continue
            node = BufferNode(
                key=f"implicit:{stage.value}", buffer_id=None, upstream=stage, downstream=None
            )
            if stage is FlowStage.RAW_RECEIPT:
                pass  # the raw intake: unlimited, and feeds the first step
            elif self.equipment[stage] == "legacy":
                pass  # today's storage: unlimited
            elif stage not in self.held_after:
                node.handover = True  # direct coupling when no buffer is designed
            else:
                node.accepts = False  # drain only
            self.implicit[stage] = node
        nodes = [*self.designed, *self.implicit.values()]
        self.inputs: dict[FlowStage, list[BufferNode]] = {
            stage: [
                n
                for n in nodes
                if (n.downstream is None or n.downstream is stage)
                and (n.upstream is None or feeds(self.route, n.upstream, stage, self.positions))
            ]
            for stage in self.route
        }
        self.nodes = nodes

    def _place_existing_lots(self) -> None:
        by_line = {
            runner.line_id: runner
            for runners in self.lines.values()
            for runner in runners
            if runner.line_id is not None
        }
        by_buffer = {n.buffer_id: n for n in self.designed}
        for lot in self.state.lots:
            if lot.status in DONE:
                continue
            if lot.status is LotStatus.PROCESSING:
                if lot.location_id is not None:
                    runner = by_line.get(lot.location_id)
                else:
                    legacy = self.lines.get(lot.stage, [])
                    runner = legacy[0] if legacy and legacy[0].legacy else None
                if runner is not None and runner.current is None:
                    runner.current = lot
                else:
                    self.orphans[lot.stage].append(lot)
                continue
            node = by_buffer.get(lot.location_id) if lot.location_id else None
            if node is None:
                node = self.implicit[lot.stage]
                lot.location_id = None
            self._put(node, lot)
            if lot.status is LotStatus.GERMINATION_HOLD and lot.available_at is not None:
                delay = (lot.available_at - self.t0).total_seconds() / 3600
                if delay < self.hours:
                    self.env.process(self._release(lot, max(0.0, delay)))
            else:
                self._ready_seq[lot.id] = self._next_seq()

    # ------------------------------------------------------------------ signals

    def _next(self, lot: Lot) -> FlowStage | None:
        return next_on_route(self.route, lot, self.positions)

    def _hold_after(self, lot: Lot, src: FlowStage) -> GerminationHold | None:
        """The germination hold a lot gets after ``src``. When an added step stands right
        after ``src``, the lot is tested after that step instead."""
        nxt = self._next(lot)
        if nxt is not None and self.anchor.get(nxt) is src:
            return None  # tested after the added step
        anchor = self.anchor.get(src)
        if anchor is not None and (anchor is not FlowStage.STEEPING or lot.needs_steeping):
            return self.holds.get(src) or self.holds.get(anchor)
        return self.holds.get(src)

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _notify(self, stage: FlowStage | None) -> None:
        if stage is None or stage not in self._stage_events:
            return
        event = self._stage_events[stage]
        self._stage_events[stage] = self.env.event()
        event.succeed()

    def _space_freed(self) -> None:
        event = self._space_event
        self._space_event = self.env.event()
        event.succeed()

    # ------------------------------------------------------------------ lot movement

    def _put(self, node: BufferNode, lot: Lot) -> None:
        node.add(lot, self.env.now)
        lot.location_id = node.buffer_id
        self._node_of[lot.id] = node

    def _take(self, node: BufferNode, lot: Lot) -> None:
        node.remove(lot, self.env.now)
        del self._node_of[lot.id]

    def _choose_output(self, src: FlowStage, lot: Lot) -> BufferNode | _Sink | None:
        dst = self._next(lot)
        if dst is None:
            return SINK
        routes = [n for n in self.designed if n.routes(src, dst)]
        fitting = [n for n in routes if n.fits(lot)]
        if fitting:
            return max(fitting, key=lambda n: n.free_t())
        implicit = self.implicit[src]
        if src is FlowStage.RAW_RECEIPT or self.equipment.get(src) == "legacy":
            return implicit
        if not routes and implicit.handover and implicit.fits(lot):
            return implicit
        return None

    def _enter(self, lot: Lot, src: FlowStage, node: BufferNode | _Sink) -> None:
        """Hand a lot that completed ``src`` (or just arrived) to its next place."""
        now = self.env.now
        lot.progress = 0.0
        if isinstance(node, _Sink):
            if self._below_minimum(lot):  # never tested on its way: checked before sale
                self._stop(lot)
                return
            lot.status = LotStatus.SHIPPED
            lot.location_id = None
            self.sold_t += lot.tons
            # Booked as opex now; a stopped lot's materials are in its write-off instead
            # (SPEC.md#economics).
            self.sold_materials_eur += lot.materials_eur
            if lot.germination_pct is not None:
                self.sold_germination.append((lot.tons, lot.germination_pct))
            return
        self._put(node, lot)
        hold = self._hold_after(lot, src)
        if hold is not None:
            hold_h = hold.hold_days.value * 24
            if hold.after_stage in self.coverage.rapid_steps:  # the lab screens it fast
                cut_h = self.params.industry45_effects.rapid_test_hold_cut_days.value * 24
                hold_h = max(0.0, hold_h - cut_h)
                self.early_releases[hold.after_stage] += 1
            lot.status = LotStatus.GERMINATION_HOLD
            lot.available_at = self.t0 + timedelta(hours=now + hold_h)
            started = (self.t0 + timedelta(hours=now)).date()
            lot.test_history.extend(
                TestResult(test_name=t.name, after_stage=src, started=started) for t in hold.tests
            )
            if now + hold_h < self.hours:
                self.env.process(self._release(lot, hold_h))
            return
        lot.status = LotStatus.STORED if src is FlowStage.PELLETING else LotStatus.QUEUED
        self._make_available(lot, node)

    def _make_available(self, lot: Lot, node: BufferNode) -> None:
        self._ready_seq[lot.id] = self._next_seq()
        self._notify(self._next(lot))

    def _release(self, lot: Lot, delay: float) -> Generator[Any, Any, None]:
        yield self.env.timeout(delay)
        lot.status = LotStatus.STORED if lot.stage is FlowStage.PELLETING else LotStatus.QUEUED
        done = (self.t0 + timedelta(hours=self.env.now)).date()
        # Every germination test checks the lot against the sales minimum: a lot below
        # it is stopped there, not processed further (SPEC.md#lot-quality).
        below = self._below_minimum(lot)
        for test in lot.test_history:
            if test.after_stage is lot.stage and test.completed is None:
                test.completed = max(done, test.started)
                test.germination_pct = lot.germination_pct
                test.passed = not below
        lot.available_at = None
        node = self._node_of[lot.id]
        if below:
            self._take(node, lot)
            self._space_freed()
            self._stop(lot)
            return
        self._make_available(lot, node)

    def _below_minimum(self, lot: Lot) -> bool:
        """Under the sales minimum; a lot without a measured germination is not."""
        minimum = self.params.min_sales_germination_pct.value
        return lot.germination_pct is not None and lot.germination_pct < minimum

    def _stop(self, lot: Lot) -> None:
        """Stop a lot below the sales minimum after its current step: written off."""
        lot.status = LotStatus.WRITTEN_OFF
        lot.stopped_after = lot.stage
        lot.location_id = None
        lot.available_at = None
        self.below_minimum.append(lot)

    def _pick(self, runner: LineRunner) -> Lot | None:
        stage = runner.stage
        if self.orphans[stage]:
            lot = self.orphans[stage].pop(0)
            lot.location_id = runner.line_id
            return lot
        if stage is self.first and self.env.now >= self.cutoff_h - EPS:
            return None  # intake cutoff
        best: tuple[int, BufferNode, Lot] | None = None
        for node in self.inputs.get(stage, []):
            for lot in node.lots:
                if lot.status in AVAILABLE and self._next(lot) is stage:
                    seq = self._ready_seq.get(lot.id, 0)
                    if best is None or seq < best[0]:
                        best = (seq, node, lot)
        if best is None:
            return None
        _, node, lot = best
        self._take(node, lot)
        if lot.stage is FlowStage.RAW_RECEIPT and lot.purchase_eur is None:
            self._buy(lot)  # processing starts: the raw seed is used
        lot.stage = stage
        lot.status = LotStatus.PROCESSING
        lot.location_id = runner.line_id
        lot.progress = 0.0
        self._space_freed()
        return lot

    # ------------------------------------------------------------------ processes

    def _arrivals(self) -> Generator[Any, Any, None]:
        if self.campaign is None:
            return
        _, month = year_month(self.round)
        share = self.params.arrival_share_by_month.get(month)
        supply = self.params.raw_supply_t_by_campaign[self.campaign].value
        if share is None or supply <= 0:
            return
        volume = supply * share.value
        rng = self._rng("arrivals")
        low, high = RULES.raw_batch_min_t.value, RULES.raw_batch_max_t.value
        # Batches of 1-35 t that add up to exactly the month's contracted volume: each
        # draw leaves at least one minimum batch, and the last batch takes the rest.
        sizes: list[float] = []
        remaining = volume
        while remaining > 1e-9:
            size = remaining if remaining <= high else rng.uniform(low, min(high, remaining - low))
            sizes.append(size)
            remaining -= size
        times = sorted(rng.uniform(0, self.hours) for _ in sizes)
        quality = self._rng("quality")  # its own stream: arrivals stay as they were
        p = self.params
        for i, (t, size) in enumerate(zip(times, sizes, strict=True), start=1):
            yield self.env.timeout(t - self.env.now)
            tons = round(size, 3)
            lot = Lot(
                id=f"L{self.round:02d}-{i:04d}",
                tons=tons,
                intake_raw_t=tons,
                raw_t=tons,
                genetic_line=rng.choice(self.params.genetic_lines),
                origin=Origin.FR if rng.random() < self.params.origin_fr_share.value else Origin.IT,
                status=LotStatus.QUEUED,
                stage=FlowStage.RAW_RECEIPT,
                needs_steeping=rng.random() < self.params.steeping_share.value,
                campaign=self.campaign,
                germination_pct=min(
                    100.0,
                    max(
                        0.0,
                        quality.gauss(p.raw_germination_pct.value, p.raw_germination_sd_pct.value),
                    ),
                ),
                waste_share=min(
                    0.5, max(0.0, quality.gauss(p.raw_waste_share.value, p.raw_waste_sd.value))
                ),
            )
            self.state.lots.append(lot)
            self.raw_arrived_t += tons
            node = self._choose_output(FlowStage.RAW_RECEIPT, lot)
            assert isinstance(node, BufferNode)  # the raw intake always accepts
            self._enter(lot, FlowStage.RAW_RECEIPT, node)

    def _lot_hours(self, runner: LineRunner, lot: Lot) -> float:
        """Legacy capacity is in harvested raw t, a new line's in t of input mass."""
        return (lot.intake_raw_t if runner.legacy else lot.tons) / runner.rate

    def _buy(self, lot: Lot) -> None:
        """Book the lot's raw seed at its genetic line's purchase price per harvested ton
        (SPEC.md#raw-material-purchases)."""
        lot.purchase_eur = self.params.raw_price(lot.genetic_line) * lot.intake_raw_t
        self.raw_purchased_eur += lot.purchase_eur

    def _ttf(self, runner: LineRunner) -> float:
        """Running hours until the line's next breakdown."""
        if runner.legacy or not runner.process_machines:
            return INF
        rate = sum(1 / self._mtbf(m, spec, runner.stage) for m, spec in runner.process_machines)
        return INF if rate <= 0 else runner.rng.expovariate(rate)

    def _repair(self, runner: LineRunner) -> Generator[Any, Any, None]:
        weights = [1 / self._mtbf(m, spec, runner.stage) for m, spec in runner.process_machines]
        machine, spec = runner.rng.choices(runner.process_machines, weights=weights)[0]
        hours = runner.rng.expovariate(1 / self._mttr(machine, spec))
        start = self.env.now
        machine.down_until = self.t0 + timedelta(hours=start + hours)
        runner.down_since = start
        self.events.append(
            SimEvent(
                kind="breakdown",
                at=self.t0 + timedelta(hours=start),
                subject=machine.id,
                detail=f"{runner.key} stopped for {hours:.1f} h",
            )
        )
        yield self.env.timeout(hours)
        runner.down_h += runner.schedule.overlap(start, self.env.now)
        runner.down_since = None
        machine.down_until = None

    def _run_line(self, runner: LineRunner) -> Generator[Any, Any, None]:
        env = self.env
        if runner.down_until_h > 0:
            runner.down_since = 0.0
            yield env.timeout(runner.down_until_h)
            runner.down_h += runner.schedule.overlap(0.0, env.now)
            runner.down_since = None
            for machine, _ in runner.process_machines:
                machine.down_until = None
        ttf = self._ttf(runner)
        while True:
            now = env.now
            if ttf <= EPS:
                yield from self._repair(runner)
                ttf = self._ttf(runner)
                continue
            start = runner.schedule.next_start(now)
            if start is None:
                return
            if start > now + EPS:
                yield env.timeout(start - now)
                continue
            lot = runner.current or self._pick(runner)
            if lot is None:
                yield self._stage_events[runner.stage] | env.timeout(
                    runner.schedule.interval_end(now) - now
                )
                runner.starved_h += env.now - now
                continue
            runner.current = lot
            if lot.progress < 1 - EPS:
                total = self._lot_hours(runner, lot)
                remaining = (1 - lot.progress) * total
                chunk = min(remaining, runner.schedule.interval_end(now) - now, ttf)
                yield env.timeout(chunk)
                runner.busy_h += chunk
                ttf -= chunk
                lot.progress = 1.0 if chunk >= remaining - EPS else lot.progress + chunk / total
                if lot.progress >= 1 - EPS:
                    lot.progress = 1.0
                    self._complete(runner, lot)
                continue
            # Finished: hand the lot on, waiting while the next buffer is full.
            blocked_from = env.now
            node = self._choose_output(runner.stage, lot)
            while node is None:
                runner.blocked_since = blocked_from
                self._warn_no_buffer(runner.stage, lot)
                yield self._space_event
                node = self._choose_output(runner.stage, lot)
            runner.blocked_since = None
            runner.blocked_h += runner.schedule.overlap(blocked_from, env.now)
            self._enter(lot, runner.stage, node)
            runner.current = None

    def _complete(self, runner: LineRunner, lot: Lot) -> None:
        """The step is done: the lot's mass, waste, sorted-out seed and germination change
        as the line does (SPEC.md#lot-quality)."""
        stage = runner.stage
        mass_in = lot.tons
        runner.lots_done += 1
        runner.tons_in += mass_in
        waste_t = lot.tons * lot.waste_share * (1 - runner.waste_removal)
        if runner.loss_cut > 0:  # inline quality: the good seed the cut kept
            kept = lot.raw_t * runner.seed_reject * runner.loss_cut / (1 - runner.loss_cut)
            self.seed_kept[stage][0] += kept
            self.seed_kept[stage][1] += kept * self.params.raw_price(lot.genetic_line)
        if runner.seed_reject > 0:  # process loss: good seed lost, gives no units
            lost = lot.raw_t * runner.seed_reject
            lot.raw_t -= lost
            entry = self.sorted_out[(lot.campaign, stage)]
            entry[0] += 1
            entry[1] += lost
            entry[2] += lost * self.params.raw_price(lot.genetic_line)
        lot.tons = lot.tons * runner.mass_yield
        lot.waste_share = min(1.0, waste_t / lot.tons) if lot.tons > 0 else 0.0
        lot.materials_eur += self.params.materials_value(stage) * mass_in
        if lot.germination_pct is not None and runner.germination_pts:
            lot.germination_pct = min(100.0, max(0.0, lot.germination_pct + runner.germination_pts))
        runner.tons_out += lot.tons
        runner.raw_out += lot.intake_raw_t
        if stage is FlowStage.PELLETING:
            self.pelleting_seed_t += mass_in
            self.pelleting_intake_t += lot.intake_raw_t
            if self.campaign is not None:
                self.campaign_tons_raw += lot.intake_raw_t

    def _warn_no_buffer(self, stage: FlowStage, lot: Lot) -> None:
        """Only a step with a hold after it and no buffer for it (SPEC.md#flow-and-buffers);
        a full hand-over (direct coupling) or full buffers are ordinary blocking."""
        dst = self._next(lot)
        if stage in self._warned or dst is None:
            return
        if self.implicit[stage].handover:
            return  # direct coupling: the next step has not taken the last lot yet
        if any(n.routes(stage, dst) for n in self.designed):
            return  # buffers exist but are full: ordinary blocking
        self._warned.add(stage)
        self.events.append(
            SimEvent(
                kind="no_buffer",
                at=self.t0 + timedelta(hours=self.env.now),
                subject=stage.value,
                detail=f"no buffer after {stage.value} for the germination hold; the step is "
                "blocked",
            )
        )

    # ------------------------------------------------------------------ run

    def run(self) -> MonthResult:
        for runners in self.lines.values():
            for runner in runners:
                self.env.process(self._run_line(runner))
        self.env.process(self._arrivals())
        self.env.run(until=self.hours)
        for runners in self.lines.values():
            for runner in runners:
                if runner.blocked_since is not None:
                    runner.blocked_h += runner.schedule.overlap(runner.blocked_since, self.hours)
                if runner.down_since is not None:
                    runner.down_h += runner.schedule.overlap(runner.down_since, self.hours)
        return MonthResult(
            round_=self.round,
            t0=self.t0,
            hours=self.hours,
            campaign=self.campaign,
            equipment=self.equipment,
            lines=self.lines,
            nodes=self.nodes,
            events=self.events,
            raw_arrived_t=self.raw_arrived_t,
            campaign_tons_raw=self.campaign_tons_raw,
            sold_t=self.sold_t,
            sold_germination=self.sold_germination,
            sold_materials_eur=self.sold_materials_eur,
            raw_purchased_eur=self.raw_purchased_eur,
            pelleting_seed_t=self.pelleting_seed_t,
            pelleting_intake_t=self.pelleting_intake_t,
            sorted_out=dict(self.sorted_out),
            below_minimum=self.below_minimum,
            coverage=self.coverage,
            seed_kept=dict(self.seed_kept),
            early_releases=dict(self.early_releases),
        )
