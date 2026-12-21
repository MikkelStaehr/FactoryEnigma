"""The team's work in one round: triage, proposals, discussion, decision, review.

Optional stages (research, discussion) stop when the round budget runs low and
leave a reserve for the decision. A run-budget stop before the decision aborts the
round, so it can be replayed on resume.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.deadlines import Deadline, item_deadline
from ubs_agents.estimates import (
    PRICE_AND_LEAD_TIME,
    estimate_problems,
    free_budget_eur,
    open_reserves,
    price_reserve,
)
from ubs_agents.research_catalog import ResearchCatalog, extract
from ubs_agents.roles import Agent, find
from ubs_agents.schemas import (
    DecisionItem,
    DecisionSubmission,
    DiscussionSubmission,
    Notebook,
    Proposal,
    ProposalsSubmission,
    RepliesSubmission,
    ResearchPlanSubmission,
    ResearchResult,
    ResearchTask,
    ReviewItem,
    ReviewSubmission,
    TriageSubmission,
)
from ubs_agents.sources import (
    FigureUse,
    figures_in_claims,
    figures_in_decision,
    normalize,
    unknown_sources,
)
from ubs_sim import FactoryState
from ubs_sim.engine import RoundReport, apply_decisions
from ubs_sim.enums import MachineCategory, StaffRole, UtilityKind, ZoneKind
from ubs_sim.models import UTILITY_UNITS
from ubs_sim.rules import ROLE_WAGE_CLASS, TOTAL_ROUNDS, hourly_rate_eur, monthly_hours

SPENDING_ACTIONS = {"order_machine", "add_buffer", "add_building", "order_utility_unit", "hire"}

RejectedBy = Literal["project_manager", "controller", "validation", "simulator"]


@dataclass
class DiscussionEntry:
    kind: Literal["challenge", "reply", "risk"]
    from_agent: str
    to_agent: str | None
    proposal_ref: str
    text: str
    stance: str | None = None


@dataclass
class RejectedItem:
    by: RejectedBy
    reason: str
    action: str | None
    payload: dict[str, Any]
    proposed_by: list[str]
    item: DecisionItem | None = None  # the decision, when the project manager decided it


@dataclass
class ResearchOutcome:
    task: ResearchTask
    status: Literal["found", "partial", "nothing_found", "not_done"]
    result: ResearchResult | None = None
    searches: int = 0
    note: str = ""


ORDER_ACTIONS = {"order_machine", "order_utility_unit", "add_buffer", "add_building"}


@dataclass
class Escalation:
    """An order the project manager decided and the controller rejected, at slack 0 or
    below to when it is needed: the steering committee (the user) decides."""

    index: int  # in the reviewed decision list
    item: DecisionItem
    controller_reason: str
    deadline: Deadline
    commitment_eur: float | None
    reserve_eur: float  # what the order adds to the reserve for estimated prices
    free_after_reserve_eur: float  # the free budget after the reserve, before the order
    answer: Literal["approve", "reject"] | None = None  # None: not escalated (flag off)
    reason: str = ""
    timed_out: bool = False  # no answer within --steer-timeout: the controller stands

    @property
    def key(self) -> str:
        d = self.item.decision
        name = (
            getattr(d, "machine_id", None)
            or getattr(getattr(d, "unit", None), "id", None)
            or getattr(getattr(d, "buffer", None), "id", None)
            or getattr(getattr(d, "building", None), "id", None)
            or str(self.index)
        )
        return f"r{self.deadline.now:02d}-{name}"


@dataclass
class RoundWork:
    mode: Literal["full", "light"] = "light"
    mode_reason: str = ""
    proposals: dict[str, Proposal] = field(default_factory=dict)  # "S-PE/P1" -> proposal
    questions: list[tuple[str, str]] = field(default_factory=list)  # (agent, question)
    concerns: list[tuple[str, str]] = field(default_factory=list)
    discussion: list[DiscussionEntry] = field(default_factory=list)
    submission: DecisionSubmission | None = None
    final: list[DecisionItem] = field(default_factory=list)
    rejected: list[RejectedItem] = field(default_factory=list)
    figures: list[FigureUse] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    research: list[ResearchOutcome] = field(default_factory=list)
    reviewed: list[DecisionItem] = field(default_factory=list)  # the list the review saw
    controller_rejected: dict[int, RejectedItem] = field(default_factory=dict)
    escalations: list[Escalation] = field(default_factory=list)
    # The controller's own assessment of each spending decision (index in `reviewed`).
    review: dict[int, ReviewItem] = field(default_factory=dict)

    def reviewed_index(self, item: DecisionItem) -> int | None:
        """The index of a final decision in the list the review saw."""
        return next((i for i, it in enumerate(self.reviewed) if it is item), None)

    @property
    def decisions(self) -> list[Any]:
        return [item.decision for item in self.final]


def apply_steering(work: RoundWork) -> None:
    """The steering committee's answers: an approved order goes back into the decision
    list, in its place; a rejected one stays rejected."""
    approved = {e.index for e in work.escalations if e.answer == "approve"}
    if not approved:
        return
    for index in approved:
        rejected = work.controller_rejected.pop(index, None)
        if rejected is not None and rejected in work.rejected:
            work.rejected.remove(rejected)
    still = set(work.controller_rejected)
    work.final = [item for i, item in enumerate(work.reviewed) if i not in still]


def notebook_index(item: str, prefix: str, count: int) -> int | None:
    """The 0-based index of a notebook item number such as 'P3' or 'O2', if it exists."""
    match = re.fullmatch(rf"\[?{prefix}(\d+)\]?", item.strip().upper())
    if match is None:
        return None
    index = int(match.group(1)) - 1
    return index if 0 <= index < count else None


def dump_decision(decision: Any) -> dict[str, Any]:
    return decision.model_dump(mode="json", exclude_none=True)


def agent_of(ref: str) -> str:
    return ref.split("/", 1)[0].strip()


# A proposal ref's agent and number at its start; models now and then add text after it
# ("S-OT/P2 (U-EXT-2)").
_REF = re.compile(r"\s*([^/\s]+)\s*/\s*(P\d+)('*)", re.IGNORECASE)


def resolve_ref(ref: str, proposals: Mapping[str, Any]) -> str | None:
    """The key of the proposal a ref names: the ref itself, or the proposal with the same
    agent and P-number when the model wrote more ("S-OT/P2 (U-EXT-2)" -> "S-OT/P2").
    None when no proposal matches."""
    if ref in proposals:
        return ref
    match = _REF.match(ref)
    if match is None:
        return None
    agent, number, primes = match.groups()
    want = (agent.upper(), number.upper(), primes)
    for key in proposals:
        found = _REF.fullmatch(key)
        if found and (found[1].upper(), found[2].upper(), found[3]) == want:
            return key
    return None


def canonical_ref(ref: str, proposals: Mapping[str, Any]) -> str:
    """The proposal's key when the ref names one, else the ref as written (a staff id)."""
    return resolve_ref(ref, proposals) or ref


def decision_specs(state: FactoryState, items: list[DecisionItem]) -> dict[str, Any]:
    """The machine specs known to a decision list: the state's catalog and the list's own."""
    specs: dict[str, Any] = {s.id: s for s in state.machine_catalog}
    for other in items:
        if other.decision.action == "add_machine_spec":
            specs[other.decision.spec.id] = other.decision.spec
    return specs


def decision_price(state: FactoryState, item: DecisionItem, items: list[DecisionItem]) -> Any:
    """The price Figure a spending decision commits (None for hires and free steps)."""
    d = item.decision
    if d.action == "order_machine":
        spec = decision_specs(state, items).get(d.spec_id)
        return spec.price_eur if spec else None
    if d.action == "add_buffer":
        return d.buffer.price_eur
    if d.action == "add_building":
        return d.building.price_eur
    if d.action == "order_utility_unit":
        return d.unit.price_eur
    return None


DEPENDENCY = "ordered equipment:"  # marks the plan problems that do not void the plan


def order_dependencies(state: FactoryState) -> list[tuple[str, str]]:
    """What ordered machines depend on that is not ordered yet: utility capacity ready by
    the round each machine is ready. One (machine id, what it lacks) per machine."""
    specs = {s.id: s for s in state.machine_catalog}
    out = []
    for m in state.machines:
        spec = specs.get(m.spec_id)
        ready = m.ready_round(spec) if spec is not None else None
        if spec is None or m.ordered_round is None or ready is None:
            continue
        short = []
        for kind in UtilityKind:
            need = spec.utility_demand(kind)
            capacity = state.utility_capacity(kind, ready)
            demand = state.utility_demand(kind, ready)
            if need > 0 and capacity < demand:
                unit = UTILITY_UNITS[kind]
                short.append(
                    f"{kind.value} {need:,.0f} {unit} (ready by then: {capacity:,.0f} of "
                    f"{demand:,.0f} {unit})"
                )
        if short:
            out.append(
                (
                    m.id,
                    f"{m.id} ({spec.model}) is ready in round {ready} and needs "
                    f"{'; '.join(short)}. The supply units must be ordered in time for "
                    f"their lead time and commissioning to end before round {ready}.",
                )
            )
    return out


def ordered_ids(state: FactoryState) -> set[str]:
    machines = {m.id for m in state.machines if m.ordered_round is not None}
    return machines | {u.id for u in state.utilities.units if u.ordered_round is not None}


# Estimates that need no search first: prices come from the price catalog, the rest are
# planning numbers.
NOT_TECHNICAL = PRICE_AND_LEAD_TIME | {"useful_life_years", "commissioning_months"}


def _field(path: str) -> str:
    """The field at the end of a figure path, e.g. 'spec.price_eur' -> 'price_eur'."""
    return path.rsplit(".", 1)[-1].split("[", 1)[0]


def _query_key(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().strip("\"'").lower())


# ---------------------------------------------------------------------- task texts

TRIAGE_TASK = """# Your task: triage round {round}
Decide whether this round needs a FULL team round (every member researches and proposes,
then a discussion) or a LIGHT round (you decide alone, no research, no discussion).
Choose full only when decisions with real consequences are due now: ordering long-lead
equipment, legacy removal timing, hires, buffers or utilities for coming campaigns, or
reacting to problems in last month's report. Otherwise choose light. Call submit_triage."""

RESEARCH_PLAN_TASK = """# Your task: plan this round's research
LIMITS (a plan over them is sent back): at most {max_tasks} tasks in total, and at most
{per_agent} tasks per member. When a member already has {per_agent}, give the next task to
another member or leave it for next round.
PRIORITY: list the tasks most important first. Members research in that order, and when
the round's budget runs short, the last tasks are cut.
ORDERED EQUIPMENT FIRST: what equipment already ordered depends on comes before
everything else. Give it a task, set `for_order` to the ordered machine's or unit's id,
and put it first.
{dependencies}
Data the team is missing (from the machine catalog and the state):
{gaps}
The notebook's open questions and the research catalog are in the briefing above: do not
hand out what the research catalog already answers.
Hand out concrete research tasks to the member whose area it is (any staff id:
{agents}). For each: who, exactly what to find (e.g. "capacity, power, utilities and
dimensions of seed cleaning/calibration lines for 2-4 t/h") and why: which decision it
unblocks now, and the step or area it is about (`stage`). Research is for technical data
only: prices come from the price catalog in the briefing, so hand out no price tasks.
Mark a task `equipment: true` when it asks for data on machines or units (capacity,
power, dimensions). Prefer tasks that let the team order the long-lead items in time for
campaign 2. Call submit_research_plan."""

RESEARCH_DUTY = """
Research tasks assigned to you this round ([equipment]: data on machines or units):
{tasks}
Start from the research catalog in the briefing: its extracts are valid sources (cite the
URL) and need no new fetch. Fetch a catalog page again only if something specific is
missing in its extract, and then list it in `refetched` with what was missing. Every page
you fetch is added to the catalog after your call.
Run at least one web_search of its own for every task, and search again with other words
if the first finds nothing useful.
Research is for technical data only: do not search for prices, they come from the price
catalog in the briefing. An equipment task is done when, for the machine or unit it asks
about, you have capacity, power (kW) and dimensions from a datasheet or product page you
fetched with web_fetch.
Work towards that, not towards a number of searches: fetch the supplier websites in the
briefing and follow their product pages, search e.g. "<supplier> <machine type>
datasheet", and fetch the promising datasheets. Search results and snippets are leads,
not datasheets. While something is missing, keep searching and fetching until the task is
done or your searches and fetches are used up.
Report one item per task id in `research`:
- `status`: found when the task is done (an equipment task as defined above, any other
  task when you have the key numbers asked for), partial when something is still
  missing, nothing_found when you found none of it,
- `findings`: what you found, with the key numbers,
- `queries`: the web_search queries you ran for this task, exactly as you ran them,
- `sources`: the URLs you used (retrieved this round),
- `datasheets`: for an equipment task, the datasheets or product pages you fetched that
  the capacity, kW and dimensions come from,
- `nothing_found_reason`: for partial or nothing_found, exactly what is still missing and
  why."""

PROPOSALS_TASK = """# Your task: proposals for round {round}
Propose the decisions this round that fall within your responsibility. You may use up to
{searches} web searches and {fetches} web fetches.{duty}
- Give each proposal an id (P1, P2, ...), its decisions in the order they must be applied,
  a short rationale, every number you rely on in `figures`, and `est_cost_eur` (capex it
  commits, 0 if none).
- Inside decisions every number is a Figure: {{"value": 4.0, "source": "<retrieved URL or
  SPEC.md#section>"}} or {{"value": 4.0, "estimate": "<basis>", "confidence": "medium"}}.
- Technical data (capacity, kW, utilities, dimensions) should come from supplier
  datasheets: search for them. Estimate technical data only when no datasheet gives it,
  and only after searching.
- Prices come from the price catalog in the briefing (a price UBS has answered comes
  first): do not search for them. Price a decision as an estimate from its category,
  scaled to the item, with the catalog's interval and confidence (lower when you scale
  far), and name the category in the basis. In a Figure, e.g. {{"value": 900000,
  "estimate": "price catalog, pelleting: one line of 1.2 t/h", "interval": [600000,
  1300000], "confidence": "low"}}. Lead times are estimates too: the basis, an interval
  and a confidence. Every estimate needs a confidence; price and lead-time estimates also
  need an interval.
- If technical data on equipment in your area is not known yet (see the machine catalog
  in the briefing), research it now and put what you find in `figures`, even if you do
  not propose an order yet.
- A machine spec may also give what the machine does to the lot, from its datasheet:
  `mass_yield`, `seed_reject_share`, `waste_removal_share`, `germination_effect_pts`.
  Leave them out when no source gives them: the step's default then applies. In cleaning
  and grinding the raw material sets the mass yield, so give `seed_reject_share` there:
  the share of the good seed the machine loses (see Yield and raw seed in the briefing).
- If nothing in your area needs deciding now, submit no proposals and say why in `concerns`.
- Put questions you could not answer in `questions`.
Call submit_proposals once."""

DISCUSSION_TASK = """# Your task: lead the discussion (exchange {exchange} of {max_exchanges})
Proposals on the table:
{proposals}
{discussion}
Challenge weak points before you decide: ask up to 4 sharp questions, each to the agent
who owns the proposal (their staff id and the proposal ref). Set done=true when the
proposals are clear enough to decide. Call submit_discussion."""

REPLIES_TASK = """# Your task: answer the project manager
Your proposals:
{proposals}
Questions to you:
{questions}
For each challenged proposal, reply with support, object (withdraw it) or amend, and a
short argument. Call submit_replies."""

RISK_TASK = """# Your task: challenge the largest proposals
{proposals}
For each proposal, give your stance and the main risk with its likelihood, cost and a
mitigation. Call submit_replies with one reply per proposal ref."""

DECISION_TASK = """# Your task: decide round {round}
Proposals:
{proposals}
{discussion}
Questions the team could not answer:
{questions}
{look_back}Decide the final decision list, in the order it must be applied (a spec before a machine
ordered from it, a line before machines on it). For each decision say which proposal refs
(or staff ids) it comes from. Write a ref exactly as listed above, for example `S-OT/P2`,
with nothing after it: element ids and notes belong in the rationale. {choices} Reject the
proposals you do not take, with a reason (the same ref format). Record real disagreements
honestly (who argued what, who won, why). List open questions and plan
points for the team notebook. {notebook_rule}
Questions only UBS (the plant's owner) can answer go in `ubs_questions`, each with the
estimate the team works with until UBS answers; skip those already listed under
"Questions for UBS" in the briefing. The controller must approve
every decision that costs money, and keeps a reserve for prices that are estimates.
Call submit_decisions."""

LIGHT_DECISION_TASK = """# Your task: light round {round} ({reason})
No research and no discussion this round. {look_back}Decide only what cannot wait; an empty
list is fine. {choices} Add open questions and plan points for the notebook, and new
questions for UBS with the team's working estimate. {notebook_rule} Call submit_decisions."""

CHOICES_RULE = """For each decision also give `alternatives` (the options not taken, waiting or
doing nothing included, each with why not in one line; for a free, reversible step one is
enough) and `key_assumption` (the number or assumption it rests on most, and what would
have to change to decide otherwise)."""

LOOK_BACK = """Last round's decisions (round {previous_round}), with the assumptions they rested on:
{previous}
Start with `last_round_review`: four short points, one sentence each: what we expected
from last round's decisions, what happened (last month's report in the briefing), which
of their key assumptions were confirmed or refuted, and what we adjust.
"""

REVIEW_TASK = """# Your task: approve or reject spending (round {round})
Budget: {budget}
Decisions that cost money (index, decision, commitment, price basis, deadline):
{items}
Sources were checked by the code before this review: every cited URL was retrieved in
this run or is in the research catalog. Do not judge sources or whether a figure was
retrieved. The known facts in the briefing are settled. Judge the money and the timing:
- the budget and the reserve: you may approve orders at estimated prices, but only with
  a reserve: after your approvals, the free budget must still cover the reserve for
  every undelivered item bought at an estimated price ({shares} of the estimated price;
  an estimate without a confidence counts as low). {totals}
- whether the price fits the price catalog, and the size of the order;
- what a rejection costs in time: each item's deadline and slack. At slack 0 or below,
  a rejection means the item is not ready when it is needed.
Approve or reject each index, with a reason you would defend to the board.
Call submit_review with one item per index."""


NOTEBOOK_RULE = """Keep the notebook in the briefing current: close the open
questions that are answered or no longer relevant and the plan items that are done or out
of date (`close_questions`, `close_plan`, by number, with a reason). The notebook keeps at
most {max_plan} plan items and {max_questions} open questions: close or merge the least
important ones rather than adding past that. Known facts: add what the team has
established and should not research or debate again (`add_facts`, one sentence with its
basis), and close one that no longer holds (`close_facts`, by number); at most
{max_facts} in all. No plan item may wait for a supplier quote:
there are none in this simulation, so decide on estimates with the controller's
reserve."""


class TeamRound:
    def __init__(
        self,
        caller: AgentCaller,
        state: FactoryState,
        report: RoundReport | None,
        agents: list[Agent],
        config: AgentConfig,
        first_round_of_run: bool,
        notebook: Notebook | None = None,
        catalog: ResearchCatalog | None = None,
        previous: str | None = None,
        retro_round: bool = False,
    ) -> None:
        self.caller = caller
        # Last round's decisions with their key assumptions (None in round 1).
        self.previous = previous
        self.notebook = notebook or Notebook()
        self.catalog = catalog
        self.state = state
        self.report = report
        self.agents = agents
        self.config = config
        self.first = first_round_of_run
        self.work = RoundWork()
        self.pm = find(agents, StaffRole.PROJECT_MANAGER)
        self.controller = find(agents, StaffRole.CONTROLLER)
        self.risk = find(agents, StaffRole.RISK_MANAGER)
        limits = config.limits
        # What each stage leaves for the later ones: research the discussion's and the
        # decision's reserves, the discussion the decision's, the decision the review's.
        # In a campaign's retro round every stage also leaves the retro's reserve.
        self.retro_reserve = limits.retro_reserve_usd if retro_round else 0.0
        self.reserve = limits.decision_reserve_usd + self.retro_reserve
        self.research_reserve = (
            limits.decision_reserve_usd + limits.discussion_reserve_usd + self.retro_reserve
        )
        self.review_reserve = limits.review_reserve_usd + self.retro_reserve
        self.pm_id = self.pm.staff_id if self.pm else ""

    def run(self) -> RoundWork:
        self.work.mode, self.work.mode_reason = self.triage()
        if self.work.mode == "full":
            self.plan_research()
            self.proposals()
            self.discuss()
        items = self.decide()
        self.work.final = self.review(items)
        self.work.notes += self.caller.notes
        return self.work

    # ------------------------------------------------------------------ triage

    def triage(self) -> tuple[Literal["full", "light"], str]:
        r = self.state.current_round
        if self.first:
            return "full", "first round of the run"
        if r in self.config.always_full_rounds:
            return "full", f"round {r} is always a full round"
        if self.report is not None:
            kinds = sorted(
                {e.kind for e in self.report.events} & set(self.config.full_round_events)
            )
            if kinds:
                return "full", f"last month's events: {', '.join(kinds)}"
            if self.report.rejected_decisions:
                return "full", "decisions were rejected last month"
        if self.pm is None:
            return "light", "no project manager employed"
        try:
            sub, _ = self.caller.call(
                agent=self.pm,
                stage="triage",
                task=TRIAGE_TASK.format(round=r),
                submission=TriageSubmission,
                tool_name="submit_triage",
                tool_description="Submit full or light for this round, with a reason.",
                effort=self.config.effort.summarizer,
                reserve=self.research_reserve,
            )
        except BudgetExceeded as exc:
            if exc.scope == "run":
                raise
            return "light", "round budget too low for triage"
        if sub is None:
            return "light", "triage failed"
        return sub.mode, sub.reason

    # ------------------------------------------------------------------ research plan

    def research_gaps(self) -> list[str]:
        """What the catalog and the state do not cover yet."""
        state = self.state
        gaps = []
        stages = {s.stage for s in state.machine_catalog if s.stage is not None}
        gaps += [
            f"no machine spec in the catalog for {stage.value}"
            for stage in sorted(
                {s.stage for s in state.process_steps} - stages, key=lambda s: s.order
            )
        ]
        kinds = {u.kind for u in state.utilities.units}
        gaps += [
            f"no {kind.value} supply unit ordered" for kind in UtilityKind if kind not in kinds
        ]
        if not any(z.kind is ZoneKind.ANALYSIS_LAB for z in state.site.zones):
            gaps.append("no analysis lab zone (CT, spectral) designed")
        categories = {s.category for s in state.machine_catalog}
        if MachineCategory.SAMPLING not in categories:
            gaps.append("no sampling equipment with sample division in the catalog")
        if not state.buffers:
            gaps.append("no buffers for germination holds")
        return gaps

    def plan_research(self) -> None:
        if self.pm is None:
            return
        limits = self.config.limits
        known = {a.staff_id for a in self.agents}

        def check(sub: ResearchPlanSubmission) -> list[str]:
            problems = []
            if len(sub.tasks) > limits.max_research_tasks:
                problems.append(f"at most {limits.max_research_tasks} tasks")
            per_agent: dict[str, int] = {}
            for t in sub.tasks:
                if t.agent not in known:
                    problems.append(f"{t.agent!r} is not a team member")
                per_agent[t.agent] = per_agent.get(t.agent, 0) + 1
            problems += [
                f"{a} has {n} tasks; at most {limits.max_research_tasks_per_agent} per member"
                for a, n in per_agent.items()
                if n > limits.max_research_tasks_per_agent
            ]
            ids = [t.id for t in sub.tasks]
            if len(set(ids)) != len(ids):
                problems.append("task ids must be unique")
            return problems + self._dependency_problems(sub, deps)

        gaps = self.research_gaps()
        deps = order_dependencies(self.state)
        dependencies = (
            "What ordered equipment still lacks (a plan without a task for it is sent back):\n"
            + "\n".join(f"- {text}" for _, text in deps)
            if deps
            else "Nothing ordered lacks supply at the moment."
        )
        try:
            sub, errors = self.caller.call(
                agent=self.pm,
                stage="research_plan",
                task=RESEARCH_PLAN_TASK.format(
                    gaps="\n".join(f"- {g}" for g in gaps) or "- (nothing obvious)",
                    max_tasks=limits.max_research_tasks,
                    per_agent=limits.max_research_tasks_per_agent,
                    agents=", ".join(sorted(known)),
                    dependencies=dependencies,
                ),
                submission=ResearchPlanSubmission,
                tool_name="submit_research_plan",
                tool_description="Submit the research tasks for this round.",
                effort=self.config.effort.research_plan,
                reserve=self.research_reserve,
                meta={"gaps": gaps, "agents": sorted(known), "dependencies": [d for d, _ in deps]},
                validate=check,
            )
        except BudgetExceeded as exc:
            if exc.scope == "run":
                raise
            self.work.notes.append("no research plan: round budget reserved for the decision")
            return
        if sub is None or [e for e in errors if not e.startswith(DEPENDENCY)]:
            self.work.notes.append("the research plan failed; no tasks this round")
            return
        if errors:  # still after the retry: kept, and noted
            self.work.notes += [f"research plan: {e}" for e in errors]
        known_ids = ordered_ids(self.state)
        for t in sub.tasks:
            if t.for_order is not None and t.for_order not in known_ids:
                t.for_order = None
        # Ordered equipment first, whatever the plan's order; otherwise the plan's order.
        tasks = sorted(sub.tasks, key=lambda t: t.for_order is None)
        if [t.id for t in tasks] != [t.id for t in sub.tasks]:
            self.work.notes.append(
                "research plan: tasks for ordered equipment moved first: "
                + ", ".join(t.id for t in tasks if t.for_order)
            )
        self.work.research = [ResearchOutcome(task=t, status="not_done") for t in tasks]

    def _dependency_problems(
        self, sub: ResearchPlanSubmission, deps: list[tuple[str, str]]
    ) -> list[str]:
        known_ids = ordered_ids(self.state)
        problems = [
            f"{DEPENDENCY} task {t.id} sets for_order {t.for_order!r}, which is not ordered "
            f"equipment (ordered: {', '.join(sorted(known_ids)) or 'none'})"
            for t in sub.tasks
            if t.for_order is not None and t.for_order not in known_ids
        ]
        covered = {t.for_order for t in sub.tasks if t.for_order}
        missing = [d for d, _ in deps if d not in covered]
        if missing:
            problems.append(
                f"{DEPENDENCY} {', '.join(missing)} depend(s) on supply that no task "
                "researches; give each a task with `for_order` set, first in the plan"
            )
        return problems

    def _covered(self, tasks: list[ResearchOutcome]) -> bool:
        """Whether the research catalog covers every task of a member: each names a step
        or area with enough catalog pages that have figures."""
        if not tasks or self.catalog is None:
            return False
        need = self.config.limits.catalog_covered_entries
        return all(
            o.task.stage is not None and self.catalog.pages_with_figures(o.task.stage) >= need
            for o in tasks
        )

    def _by_priority(self) -> list[Agent]:
        """Members in the order of their most important task (the plan's order), then
        the members without tasks, in their usual order."""
        rank: dict[str, int] = {}
        for i, outcome in enumerate(self.work.research):
            rank.setdefault(outcome.task.agent, i)
        last = len(self.work.research)
        return sorted(self.agents, key=lambda a: rank.get(a.staff_id, last))

    def _tasks_for(self, agent: Agent) -> list[ResearchOutcome]:
        return [o for o in self.work.research if o.task.agent == agent.staff_id]

    def _ran_queries(self) -> set[str] | None:
        """Queries run in the current call, or None if some searches hid their query."""
        ran = {_query_key(q) for q in self.caller.call_queries}
        return ran if len(self.caller.call_queries) >= self.caller.call_searches else None

    def _task_problems(self, task: ResearchTask, result: ResearchResult | None) -> list[str]:
        task_id = task.id
        if result is None:
            return [f"no research result for task {task_id}"]
        problems = []
        queries = [q for q in result.queries if q.strip()]
        if not queries:
            problems.append(
                f"task {task_id}: list the web_search queries you ran for it in `queries`; "
                "every task needs at least one search of its own"
            )
        # Queries listed but not run are removed after the call (_drop_unknown_sources).
        if result.status in ("found", "partial") and not result.sources:
            problems.append(f"task {task_id}: status {result.status} needs the sources you used")
        if result.status != "found" and not (result.nothing_found_reason or "").strip():
            problems.append(
                f"task {task_id}: say exactly what was not found and why in `nothing_found_reason`"
            )
        # Sources that were never retrieved are removed after the call (_drop_unknown_sources).
        return problems

    def _datasheet_problems(self, task: ResearchTask, result: ResearchResult | None) -> list[str]:
        """A found equipment task needs a fetched source for its technical numbers."""
        if result is None or not task.equipment or result.status != "found":
            return []
        sheets = [u for u in result.datasheets if u.strip()]
        if not sheets:
            return [
                f"task {task.id}: an equipment task is found only with capacity, kW and "
                "dimensions from a datasheet or product page you fetched with web_fetch: list "
                "it in `datasheets`, or report the task as partial"
            ]
        not_fetched = [u for u in sheets if not self.caller.registry.was_fetched(u)]
        if not_fetched:
            return [
                f"task {task.id}: {not_fetched} were not fetched with web_fetch in this run; "
                "fetch the datasheet, or report the task as partial"
            ]
        return []

    def _check_research(self, sub: ProposalsSubmission, agent: Agent) -> list[str]:
        tasks = self._tasks_for(agent)
        if not tasks:
            return []
        problems = []
        if self.caller.call_searches < len(tasks):
            problems.append(
                f"you have {len(tasks)} research task(s) but ran {self.caller.call_searches} "
                "web search(es): run at least one web_search for every task"
            )
        results = {r.task_id: r for r in sub.research}
        for outcome in tasks:
            result = results.get(outcome.task.id)
            problems += self._task_problems(outcome.task, result)
            problems += self._datasheet_problems(outcome.task, result)
        listed = {
            _query_key(q) for o in tasks for q in getattr(results.get(o.task.id), "queries", [])
        }
        if len(tasks) > 1 and 0 < len(listed) < len(tasks):
            problems.append("every task needs a search of its own, not one shared search")
        return problems

    def _record_research(self, agent: Agent, sub: ProposalsSubmission | None) -> None:
        results = {r.task_id: r for r in sub.research} if sub else {}
        for outcome in self._tasks_for(agent):
            outcome.searches = self.caller.call_searches
            result = results.get(outcome.task.id)
            outcome.result = result
            problems = self._task_problems(outcome.task, result)
            if self.caller.call_searches == 0:
                problems.append("no web search made")
            sheets = self._datasheet_problems(outcome.task, result)
            if problems:
                outcome.note = "; ".join(problems + sheets)
            elif sheets:  # by definition the task is not done: something is missing
                outcome.status = "partial"
                outcome.note = (
                    "reported as found, but the technical numbers have no fetched datasheet "
                    "or product page; counted as partial"
                )
            else:
                assert result is not None
                outcome.status = result.status

    def _check_estimates(self, sub: ProposalsSubmission, agent: Agent) -> list[str]:
        """Estimates need a confidence (and an interval for prices); technical data is
        estimated only after searching (prices and lead times come from the price
        catalog, without a search)."""
        problems = []
        estimated = 0
        for proposal in sub.proposals:
            for i, decision in enumerate(proposal.decisions):
                label = f"proposal {proposal.id} decision #{i} ({decision.action})"
                problems += estimate_problems(decision, label)
                estimated += sum(
                    1
                    for f in figures_in_decision(decision, "")
                    if f.estimate and _field(f.name) not in NOT_TECHNICAL
                )
        web = (
            self.config.limits.max_web_searches_per_agent > 0
            and self.config.model_for(agent.role, "proposals") in self.config.web_tools.models
        )
        if estimated and web and self.caller.call_searches == 0:
            problems.append(
                f"you estimated {estimated} technical number(s) without a single web_search: "
                "search for datasheets first, and estimate only what you cannot find"
            )
        return problems

    # ------------------------------------------------------------------ proposals

    def proposals(self) -> None:
        limits = self.config.limits
        ordered = self._by_priority()
        for n, agent in enumerate(ordered):
            tasks = self._tasks_for(agent)
            duty = (
                RESEARCH_DUTY.format(
                    tasks="\n".join(
                        f"- [{o.task.id}]{' [equipment]' if o.task.equipment else ''} "
                        f"{o.task.what} (why: {o.task.why})"
                        for o in tasks
                    )
                )
                if tasks
                else ""
            )
            in_catalog = set(self.catalog.entries) if self.catalog else set()
            covered = self._covered(tasks)
            searches = limits.covered_web_searches if covered else limits.max_web_searches_per_agent
            fetches = limits.covered_web_fetches if covered else limits.max_web_fetches_per_agent
            if covered:
                steps = sorted({o.task.stage or "" for o in tasks})
                self.work.notes.append(
                    f"{agent.staff_id}: the research catalog covers its tasks' steps "
                    f"({', '.join(steps)}): effort {self.config.effort.covered_research}, "
                    f"{searches} searches, {fetches} fetches"
                )
            try:
                sub, errors = self.caller.call(
                    agent=agent,
                    stage="proposals",
                    task=PROPOSALS_TASK.format(
                        round=self.state.current_round,
                        searches=searches,
                        fetches=fetches,
                        duty=duty,
                    ),
                    submission=ProposalsSubmission,
                    tool_name="submit_proposals",
                    tool_description="Submit your proposals, questions and concerns.",
                    effort=self.config.effort.proposals,
                    effort_override=self.config.effort.covered_research if covered else None,
                    web=True,
                    web_searches=searches,
                    web_fetches=fetches,
                    # Consultants keep the cap their paid hours give.
                    max_tokens=None if agent.hours_per_month else limits.proposals_max_tokens,
                    reserve=self.research_reserve,
                    validate=lambda s, a=agent: (
                        self._check_sources(s, a)
                        + self._check_research(s, a)
                        + self._check_estimates(s, a)
                    ),
                    meta={"tasks": [o.task.model_dump() for o in tasks]},
                )
            except BudgetExceeded as exc:
                if exc.scope == "run":
                    raise
                cut = [o for a in ordered[n:] for o in self._tasks_for(a)]
                for outcome in cut:
                    outcome.note = (
                        "not done: the round's budget ran short, and the least important "
                        "tasks are cut"
                    )
                skipped = ", ".join(a.staff_id for a in ordered[n:])
                tasks_cut = ", ".join(o.task.id for o in cut) or "none"
                self.work.notes.append(
                    f"research stopped before {skipped}: the round's budget is kept for the "
                    f"discussion, the decision and the review; tasks cut: {tasks_cut}"
                )
                return
            if sub is not None:
                self.work.notes += [
                    f"{agent.staff_id}: {note}" for note in self._drop_unknown_sources(sub)
                ]
            self._record_research(agent, sub)
            self._catalog_pages(agent, sub, in_catalog)
            if sub is None:
                continue
            if errors:
                self.work.notes.append(f"{agent.staff_id}: {'; '.join(errors)}")
            for proposal in sub.proposals:
                ref = f"{agent.staff_id}/{proposal.id}"
                while ref in self.work.proposals:
                    ref += "'"
                self.work.proposals[ref] = proposal
                self.work.figures += figures_in_claims(proposal.figures, agent.staff_id)
            self.work.questions += [(agent.staff_id, q) for q in sub.questions]
            self.work.concerns += [(agent.staff_id, c) for c in sub.concerns]

    def _catalog_pages(
        self, agent: Agent, sub: ProposalsSubmission | None, in_catalog: set[str]
    ) -> None:
        """Add every page the agent fetched to the research catalog. A catalog page
        fetched again is extracted again only when the agent said what was missing."""
        if self.catalog is None:
            return
        documents = list(self.caller.call_documents)  # the extraction calls reset them
        missing = {
            normalize(r.url): r.missing.strip()
            for r in (sub.refetched if sub else [])
            if r.missing.strip()
        }
        added, seen = 0, set()
        for document in documents:
            key = normalize(document.url)
            if key in seen:
                continue
            seen.add(key)
            focus = None
            if key in in_catalog:
                focus = missing.get(key)
                if focus is None:
                    self.work.notes.append(
                        f"{agent.staff_id} fetched research catalog page {document.url} again "
                        "without saying what its extract was missing"
                    )
                    continue
            entry, problem = extract(
                self.caller, document, agent.staff_id, date.today(), focus, self.research_reserve
            )
            if entry is None:
                self.work.notes.append(f"research catalog: {problem}")
                continue
            self.catalog.save(entry)
            self.caller.registry.add_catalog(entry.url, entry.title, entry.round, agent.staff_id)
            added += 1
        if added:
            self.work.notes.append(
                f"research catalog: {added} page(s) from {agent.staff_id} added or updated"
            )

    def _check_sources(self, sub: ProposalsSubmission, agent: Agent) -> list[str]:
        """A source that was never retrieved (and is not in the research catalog) makes a
        proposal invalid only when one of its decisions uses it: a decision cannot do
        without one of its numbers, so the agent gets a retry. Other unknown sources
        are removed after the call (``_drop_unknown_sources``)."""
        problems = []
        for proposal in sub.proposals:
            for decision in proposal.decisions:
                uses = figures_in_decision(decision, agent.staff_id)
                problems += [
                    f"proposal {proposal.id}: {p}"
                    for p in unknown_sources(uses, self.caller.registry)
                ]
        return problems

    def _drop_unknown_sources(self, sub: ProposalsSubmission) -> list[str]:
        """Remove what rests on a URL that was never retrieved and is not in the research
        catalog: the figure that cites it, the URL from a research result, and a proposal
        whose decision still uses one after the retry. The rest is kept. Returns notes."""
        registry = self.caller.registry

        def unknown(url: str | None) -> bool:
            return bool(url) and not registry.known(url or "")

        notes = []
        ran = self._ran_queries()
        for result in sub.research:
            if ran is not None:
                not_run = [q for q in result.queries if q.strip() and _query_key(q) not in ran]
                if not_run:
                    result.queries = [q for q in result.queries if q not in not_run]
                    notes.append(
                        f"research {result.task_id}: queries removed, not run in this call: "
                        + "; ".join(not_run)
                    )
            cited = (*result.sources, *result.datasheets)
            bad = list(dict.fromkeys(u for u in cited if unknown(u)))
            if bad:
                result.sources = [u for u in result.sources if not unknown(u)]
                result.datasheets = [u for u in result.datasheets if not unknown(u)]
                notes.append(
                    f"research {result.task_id}: source(s) removed, not retrieved in this run "
                    f"and not in the research catalog: {', '.join(bad)}"
                )
        kept = []
        for proposal in sub.proposals:
            in_decisions = [
                u.source
                for d in proposal.decisions
                for u in figures_in_decision(d, "")
                if unknown(u.source)
            ]
            if in_decisions:
                notes.append(
                    f"proposal {proposal.id} dropped: its decisions cite "
                    f"{', '.join(dict.fromkeys(s or '' for s in in_decisions))}, not retrieved "
                    "in this run and not in the research catalog"
                )
                continue
            bad_claims = [c for c in proposal.figures if unknown(c.source_url)]
            if bad_claims:
                proposal.figures = [c for c in proposal.figures if not unknown(c.source_url)]
                notes += [
                    f"proposal {proposal.id}: figure {c.name!r} removed, its source "
                    f"{c.source_url} was not retrieved in this run and is not in the research "
                    "catalog"
                    for c in bad_claims
                ]
            kept.append(proposal)
        sub.proposals = kept
        return notes

    # ------------------------------------------------------------------ discussion

    def _digest(self, refs: list[str] | None = None) -> str:
        lines = []
        for ref, p in self.work.proposals.items():
            if refs is not None and ref not in refs:
                continue
            decisions = json.dumps([dump_decision(d) for d in p.decisions])
            cost = f"{p.est_cost_eur:,.0f} EUR" if p.est_cost_eur is not None else "unknown"
            lines.append(
                f"- {ref}: {p.title} (commits {cost})\n  why: {p.rationale}\n"
                f"  decisions: {decisions}"
            )
        return "\n".join(lines) or "(none)"

    def _discussion_text(self) -> str:
        if not self.work.discussion:
            return ""
        lines = ["Discussion so far:"]
        for e in self.work.discussion:
            stance = f" [{e.stance}]" if e.stance else ""
            to = f" -> {e.to_agent}" if e.to_agent else ""
            lines.append(f"- {e.kind} {e.from_agent}{to} on {e.proposal_ref}{stance}: {e.text}")
        return "\n".join(lines)

    def discuss(self) -> None:
        if not self.work.proposals or self.pm is None:
            return
        try:
            self._risk_challenges()
            for exchange in range(1, self.config.limits.max_exchanges + 1):
                if not self._exchange(exchange):
                    break
        except BudgetExceeded as exc:
            if exc.scope == "run":
                raise
            self.work.notes.append("discussion cut short: round budget reserved for the decision")

    def _risk_challenges(self) -> None:
        if self.risk is None:
            return
        ranked = sorted(
            (ref for ref in self.work.proposals if agent_of(ref) != self.risk.staff_id),
            key=lambda ref: self.work.proposals[ref].est_cost_eur or 0,
            reverse=True,
        )[: self.config.limits.risk_challenges]
        if not ranked:
            return
        sub, _ = self.caller.call(
            agent=self.risk,
            stage="risk",
            task=RISK_TASK.format(proposals=self._digest(ranked)),
            submission=RepliesSubmission,
            tool_name="submit_replies",
            tool_description="Submit one reply per proposal ref.",
            effort=self.config.effort.discussion,
            reserve=self.reserve,
            meta={"challenged_refs": ranked},
        )
        for reply in sub.replies if sub else []:
            ref = canonical_ref(reply.proposal_ref, self.work.proposals)
            self.work.discussion.append(
                DiscussionEntry(
                    "risk", self.risk.staff_id, agent_of(ref), ref, reply.argument, reply.stance
                )
            )

    def _exchange(self, exchange: int) -> bool:
        assert self.pm is not None
        known_agents = {a.staff_id for a in self.agents}

        def check(sub: DiscussionSubmission) -> list[str]:
            problems = []
            for c in sub.challenges:
                if c.to_agent not in known_agents:
                    problems.append(f"{c.to_agent!r} is not a team member")
                ref = resolve_ref(c.proposal_ref, self.work.proposals)
                if ref is None:
                    problems.append(f"{c.proposal_ref!r} is not a proposal ref")
                else:
                    c.proposal_ref = ref  # its key, without any text the model added
                if self.pm_id in (c.to_agent, agent_of(c.proposal_ref)):
                    problems.append(
                        f"{c.proposal_ref}: you cannot challenge your own proposal; challenge "
                        "other members' proposals"
                    )
            return problems

        sub, errors = self.caller.call(
            agent=self.pm,
            stage="discussion",
            task=DISCUSSION_TASK.format(
                exchange=exchange,
                max_exchanges=self.config.limits.max_exchanges,
                proposals=self._digest(),
                discussion=self._discussion_text(),
            ),
            submission=DiscussionSubmission,
            tool_name="submit_discussion",
            tool_description="Submit your challenges, or done=true.",
            effort=self.config.effort.discussion,
            reserve=self.reserve,
            meta={
                "exchange": exchange,
                "proposal_refs": [
                    ref for ref in self.work.proposals if agent_of(ref) != self.pm_id
                ],
            },
            validate=check,
        )
        if sub is None or errors or sub.done or not sub.challenges:
            return False
        by_agent: dict[str, list[Any]] = {}
        for c in sub.challenges:
            self.work.discussion.append(
                DiscussionEntry(
                    "challenge", self.pm.staff_id, c.to_agent, c.proposal_ref, c.question
                )
            )
            by_agent.setdefault(c.to_agent, []).append(c)
        for agent_id, challenges in by_agent.items():
            agent = next(a for a in self.agents if a.staff_id == agent_id)
            refs = [c.proposal_ref for c in challenges]
            reply, _ = self.caller.call(
                agent=agent,
                stage="replies",
                task=REPLIES_TASK.format(
                    proposals=self._digest(refs),
                    questions="\n".join(f"- {c.proposal_ref}: {c.question}" for c in challenges),
                ),
                submission=RepliesSubmission,
                tool_name="submit_replies",
                tool_description="Submit one reply per challenged proposal.",
                effort=self.config.effort.discussion,
                reserve=self.reserve,
                meta={"challenged_refs": refs},
            )
            for r in reply.replies if reply else []:
                ref = canonical_ref(r.proposal_ref, self.work.proposals)
                self.work.discussion.append(
                    DiscussionEntry("reply", agent_id, self.pm.staff_id, ref, r.argument, r.stance)
                )
        return True

    # ------------------------------------------------------------------ decision

    def _validate_decisions(self, sub: DecisionSubmission) -> list[str]:
        uses: list[FigureUse] = []
        errors = []
        for i, item in enumerate(sub.decisions):
            uses += figures_in_decision(item.decision, self.pm.staff_id if self.pm else "")
            errors += estimate_problems(item.decision, f"decision #{i} ({item.decision.action})")
        errors += unknown_sources(uses, self.caller.registry)
        _, _, rejected = apply_decisions(self.state, [i.decision for i in sub.decisions])
        errors += [f"decision #{o.index} ({o.action}): {o.detail}" for o in rejected]
        return errors + self._closure_problems(sub)

    def _closure_problems(self, sub: DecisionSubmission) -> list[str]:
        problems = []
        nb = self.notebook
        for prefix, what, items, closures in (
            ("P", "plan item", nb.plan, sub.close_plan),
            ("O", "open question", nb.open_questions, sub.close_questions),
            ("F", "known fact", nb.facts, sub.close_facts),
        ):
            for closure in closures:
                if notebook_index(closure.item, prefix, len(items)) is None:
                    problems.append(
                        f"notebook: {closure.item!r} is not a {what} "
                        f"({prefix}1-{prefix}{len(items)})"
                        if items
                        else f"notebook: there is no {what} to close ({closure.item!r})"
                    )
        cap = self.config.limits.notebook_max_facts
        closed = {notebook_index(c.item, "F", len(nb.facts)) for c in sub.close_facts} - {None}
        total = len(nb.facts) - len(closed) + len(sub.add_facts)
        if total > cap:
            problems.append(
                f"known facts: {total} after this decision, at most {cap}; close some "
                "(`close_facts`) or add fewer"
            )
        return problems

    def decide(self) -> list[DecisionItem]:
        if self.pm is None:
            self.work.notes.append("no project manager employed: no decisions this round")
            return []
        light = self.work.mode == "light"
        questions = "\n".join(f"- {a}: {q}" for a, q in self.work.questions) or "(none)"
        limits = self.config.limits
        rule = NOTEBOOK_RULE.format(
            max_plan=limits.notebook_max_plan,
            max_questions=limits.notebook_max_open_questions,
            max_facts=limits.notebook_max_facts,
        )
        round_ = self.state.current_round
        look_back = (
            LOOK_BACK.format(previous_round=round_ - 1, previous=self.previous or "(none)")
            if round_ > 1
            else ""
        )
        task = (
            LIGHT_DECISION_TASK.format(
                round=round_,
                reason=self.work.mode_reason,
                notebook_rule=rule,
                look_back=look_back,
                choices=CHOICES_RULE,
            )
            if light
            else DECISION_TASK.format(
                round=round_,
                proposals=self._digest(),
                discussion=self._discussion_text(),
                questions=questions,
                notebook_rule=rule,
                look_back=look_back,
                choices=CHOICES_RULE,
            )
        )
        meta = {
            "light": light,
            "discussion": bool(self.work.discussion),
            "proposals": {
                ref: {
                    "id": p.id,
                    "rationale": p.rationale,
                    "decisions": [dump_decision(d) for d in p.decisions],
                }
                for ref, p in self.work.proposals.items()
            },
        }
        try:
            sub, errors = self.caller.call(
                agent=self.pm,
                stage="decision",
                task=task,
                submission=DecisionSubmission,
                tool_name="submit_decisions",
                tool_description="Submit the final decision list and the round's record.",
                effort=self.config.effort.decision,
                reserve=self.review_reserve,
                meta=meta,
                validate=self._validate_decisions,
            )
        except BudgetExceeded as exc:
            if exc.scope == "run":
                raise
            self.work.notes.append("round budget exhausted before the decision: no decisions")
            return []
        if sub is None:
            self.work.notes.append("the project manager's decision failed: no decisions")
            return []
        if round_ == 1:
            sub.last_round_review = None  # nothing to look back on
        elif sub.last_round_review is None:
            self.work.notes.append("the project manager gave no look back on last round")
        missing = [
            i + 1
            for i, item in enumerate(sub.decisions)
            if not item.alternatives or item.key_assumption is None
        ]
        if missing:
            self.work.notes.append(
                "the project manager gave no alternatives or no key assumption for "
                f"decision(s) {', '.join(map(str, missing))}"
            )
        proposals = self.work.proposals
        for item in sub.decisions:  # "S-OT/P2 (U-EXT-2)" -> "S-OT/P2"
            item.proposed_by = [canonical_ref(ref, proposals) for ref in item.proposed_by]
        for r in sub.rejected:
            r.proposal_ref = canonical_ref(r.proposal_ref, proposals)
        self.work.submission = sub
        for r in sub.rejected:
            proposal = proposals.get(r.proposal_ref)
            self.work.rejected.append(
                RejectedItem(
                    "project_manager",
                    r.reason,
                    ",".join(d.action for d in proposal.decisions) if proposal else None,
                    {"proposal_ref": r.proposal_ref},
                    [r.proposal_ref],
                )
            )
        items = list(sub.decisions)
        if errors:  # still invalid after the retry: drop what the simulator would reject
            items = self._drop_invalid(items)
        for item in items:
            owner = agent_of(item.proposed_by[0]) if item.proposed_by else self.pm.staff_id
            self.work.figures += figures_in_decision(item.decision, owner)
        return items

    def _drop_invalid(self, items: list[DecisionItem]) -> list[DecisionItem]:
        _, _, rejected = apply_decisions(self.state, [i.decision for i in items])
        bad = {o.index: o.detail for o in rejected}
        uses_ok = []
        for index, item in enumerate(items):
            problems = unknown_sources(figures_in_decision(item.decision, ""), self.caller.registry)
            if index in bad or problems:
                self.work.rejected.append(
                    RejectedItem(
                        "validation",
                        bad.get(index) or "; ".join(problems),
                        item.decision.action,
                        dump_decision(item.decision),
                        item.proposed_by,
                        item,
                    )
                )
            else:
                uses_ok.append(item)
        return uses_ok

    # ------------------------------------------------------------------ review

    def _specs(self, items: list[DecisionItem]) -> dict[str, Any]:
        return decision_specs(self.state, items)

    def _price(self, item: DecisionItem, items: list[DecisionItem]) -> Any:
        """The price Figure a spending decision commits (None for hires)."""
        return decision_price(self.state, item, items)

    def _commitment_eur(self, item: DecisionItem, items: list[DecisionItem]) -> float | None:
        d = item.decision
        if d.action == "hire":
            hours = d.hours_per_month or monthly_hours()
            rounds_left = TOTAL_ROUNDS - self.state.current_round + 1
            return hourly_rate_eur(ROLE_WAGE_CLASS[d.role]) * hours * rounds_left
        price = self._price(item, items)
        return price.value if price is not None else None

    def _after(self, items: list[DecisionItem], dropped: set[int]) -> tuple[float, float]:
        """Free budget and the estimate reserve needed if ``dropped`` are left out."""
        kept = [it.decision for i, it in enumerate(items) if i not in dropped]
        state, _, _ = apply_decisions(self.state, kept)
        need = sum(x.reserve_eur for x in open_reserves(state, self.config.estimate_reserve))
        return free_budget_eur(state), need

    def review(self, items: list[DecisionItem]) -> list[DecisionItem]:
        self.work.reviewed = list(items)
        spending = [i for i, it in enumerate(items) if it.decision.action in SPENDING_ACTIONS]
        if not spending:
            return items
        rejected: dict[int, str] = {}
        own: set[int] = set()  # rejected by the controller's own review
        if self.controller is None:
            rejected = {i: "no controller employed to approve spending" for i in spending}
        else:
            rejected, own = self._controller_review(items, spending)
        final = []
        for index, item in enumerate(items):
            if index in rejected:
                entry = RejectedItem(
                    "controller",
                    rejected[index],
                    item.decision.action,
                    dump_decision(item.decision),
                    item.proposed_by,
                    item,
                )
                self.work.rejected.append(entry)
                self.work.controller_rejected[index] = entry
            else:
                final.append(item)
        self.work.escalations = self._escalations(items, rejected, own)
        return final

    def _deadline(self, items: list[DecisionItem], index: int) -> Deadline | None:
        return item_deadline(self.state, items[index].decision, self._specs(items))

    def _escalations(
        self, items: list[DecisionItem], rejected: dict[int, str], own: set[int]
    ) -> list[Escalation]:
        """Orders the controller itself rejected at slack 0 or below."""
        shares = self.config.estimate_reserve
        held = sum(x.reserve_eur for x in open_reserves(self.state, shares))
        free = free_budget_eur(self.state) - held
        out = []
        for i in sorted(own):
            if items[i].decision.action not in ORDER_ACTIONS:
                continue
            deadline = self._deadline(items, i)
            if deadline is None or deadline.slack > 0:
                continue
            reserve = price_reserve("", self._price(items[i], items), shares)
            out.append(
                Escalation(
                    index=i,
                    item=items[i],
                    controller_reason=rejected[i],
                    deadline=deadline,
                    commitment_eur=self._commitment_eur(items[i], items),
                    reserve_eur=reserve.reserve_eur if reserve else 0.0,
                    free_after_reserve_eur=free,
                )
            )
        return out

    def _controller_review(
        self, items: list[DecisionItem], spending: list[int]
    ) -> tuple[dict[int, str], set[int]]:
        """Rejections (index -> reason), and which of them the controller made itself
        (the rest: no review, or the reserve rule)."""
        assert self.controller is not None
        shares = self.config.estimate_reserve
        budget = self.state.ledger.capex_budget
        committed = self.state.committed_capex_eur()
        held = sum(x.reserve_eur for x in open_reserves(self.state, shares))
        budget_text = (
            f"EUR {budget.budget_eur.value:,.0f}; committed EUR {committed:,.0f}; free to "
            f"commit EUR {budget.budget_eur.value - committed:,.0f}, of which EUR {held:,.0f} "
            "is held as reserve for undelivered equipment bought at estimated prices"
        )
        lines = []
        for i in spending:
            amount = self._commitment_eur(items[i], items)
            cost = f"EUR {amount:,.0f}" if amount is not None else "unknown"
            price = self._price(items[i], items)
            reserve = price_reserve("", price, shares)
            if reserve is not None:
                interval = (
                    f", interval EUR {price.interval[0]:,.0f}-{price.interval[1]:,.0f}"
                    if price.interval
                    else ""
                )
                basis = (
                    f"ESTIMATE ({reserve.confidence} confidence{interval}: {price.estimate}); "
                    f"reserve EUR {reserve.reserve_eur:,.0f}"
                )
            elif price is not None:
                basis = f"sourced ({price.source})"
            else:
                basis = "locked wage rates"
            deadline = self._deadline(items, i)
            when = f"; deadline: {deadline.text()}" if deadline is not None else ""
            lines.append(
                f"- [{i}] {json.dumps(dump_decision(items[i].decision))} -> {cost}; price: "
                f"{basis}{when}; why: {items[i].rationale}"
            )
        free_all, need_all = self._after(items, set())
        totals = (
            f"If you approve everything: free budget EUR {free_all:,.0f}, reserve needed "
            f"EUR {need_all:,.0f}."
        )

        def check(sub: ReviewSubmission) -> list[str]:
            missing = sorted(set(spending) - {item.index for item in sub.items})
            if missing:
                return [f"review every index; missing {missing}"]
            dropped = {item.index for item in sub.items if not item.approve}
            free, need = self._after(items, dropped)
            if free < need:
                return [
                    f"your approvals leave EUR {free:,.0f} free, but the reserve for estimated "
                    f"prices needs EUR {need:,.0f}: reject orders (or approve fewer) until "
                    "the free budget covers the reserve"
                ]
            return []

        try:
            sub, _ = self.caller.call(
                agent=self.controller,
                stage="review",
                task=REVIEW_TASK.format(
                    round=self.state.current_round,
                    budget=budget_text,
                    items="\n".join(lines),
                    shares=", ".join(f"{k} +{v:.0%}" for k, v in shares.items()),
                    totals=totals,
                ),
                submission=ReviewSubmission,
                tool_name="submit_review",
                tool_description="Submit approve/reject with a reason for every index.",
                effort=self.config.effort.review,
                reserve=self.retro_reserve,
                meta={"spending": spending},
                validate=check,
            )
        except BudgetExceeded:
            none = "not approved: no budget left for the controller's review"
            return {i: none for i in spending}, set()
        if sub is None:
            return {i: "not approved: the controller's review failed" for i in spending}, set()
        decided = {item.index: item for item in sub.items}
        self.work.review = {i: decided[i] for i in spending if i in decided}
        rejected = {}
        own = set()
        for i in spending:
            item = decided.get(i)
            if item is None:
                rejected[i] = "not reviewed by the controller"
            elif not item.approve:
                rejected[i] = item.reason
                own.add(i)
        # The reserve rule holds even if the controller's answer breaks it: drop the
        # latest orders at estimated prices until the free budget covers the reserve.
        for i in reversed(spending):
            free, need = self._after(items, set(rejected))
            if free >= need:
                break
            if i not in rejected and price_reserve("", self._price(items[i], items), shares):
                rejected[i] = (
                    f"the free budget (EUR {free:,.0f}) does not cover the reserve for "
                    f"estimated prices (EUR {need:,.0f})"
                )
        return rejected, own
