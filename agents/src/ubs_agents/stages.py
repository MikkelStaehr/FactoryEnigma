"""The team's work in one round: triage, proposals, discussion, decision, review.

Optional stages (research, discussion) stop when the round budget runs low and
leave a reserve for the decision. A run-budget stop before the decision aborts the
round, so it can be replayed on resume.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.roles import Agent, find
from ubs_agents.schemas import (
    DecisionItem,
    DecisionSubmission,
    DiscussionSubmission,
    Proposal,
    ProposalsSubmission,
    RepliesSubmission,
    ReviewSubmission,
    TriageSubmission,
)
from ubs_agents.sources import (
    FigureUse,
    figures_in_claims,
    figures_in_decision,
    unknown_sources,
)
from ubs_sim import FactoryState
from ubs_sim.engine import RoundReport, apply_decisions
from ubs_sim.enums import StaffRole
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

    @property
    def decisions(self) -> list[Any]:
        return [item.decision for item in self.final]


def dump_decision(decision: Any) -> dict[str, Any]:
    return decision.model_dump(mode="json", exclude_none=True)


def agent_of(ref: str) -> str:
    return ref.split("/", 1)[0]


# ---------------------------------------------------------------------- task texts

TRIAGE_TASK = """# Your task: triage round {round}
Decide whether this round needs a FULL team round (every member researches and proposes,
then a discussion) or a LIGHT round (you decide alone, no research, no discussion).
Choose full only when decisions with real consequences are due now: ordering long-lead
equipment, legacy removal timing, hires, buffers or utilities for coming campaigns, or
reacting to problems in last month's report. Otherwise choose light. Call submit_triage."""

PROPOSALS_TASK = """# Your task: proposals for round {round}
Propose the decisions this round that fall within your responsibility. You may use up to
{searches} web searches and {fetches} web fetches; search only for what changes a decision.
- Give each proposal an id (P1, P2, ...), its decisions in the order they must be applied,
  a short rationale, every number you rely on in `figures`, and `est_cost_eur` (capex it
  commits, 0 if none).
- Inside decisions every number is a Figure: {{"value": 4.0, "source": "<retrieved URL or
  SPEC.md#section>"}} or {{"value": 4.0, "estimate": "<rationale>"}}.
- If equipment, lead times or prices in your area are not known yet (see the machine
  catalog in the briefing), research them now and put what you find in `figures`, even if
  you do not propose an order yet.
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
Decide the final decision list, in the order it must be applied (a spec before a machine
ordered from it, a line before machines on it). For each decision say which proposal refs
(or staff ids) it comes from. Reject the proposals you do not take, with a reason. Record
real disagreements honestly (who argued what, who won, why). List open questions and plan
points for the team notebook. The controller must approve every decision that costs money.
Call submit_decisions."""

LIGHT_DECISION_TASK = """# Your task: light round {round} ({reason})
No research and no discussion this round. Decide only what cannot wait; an empty list is
fine. Add open questions and plan points for the notebook. Call submit_decisions."""

REVIEW_TASK = """# Your task: approve or reject spending (round {round})
Budget: {budget}
Decisions that cost money (index, decision, estimated commitment):
{items}
Approve or reject each index, with a reason you would defend to the board.
Call submit_review with one item per index."""


class TeamRound:
    def __init__(
        self,
        caller: AgentCaller,
        state: FactoryState,
        report: RoundReport | None,
        agents: list[Agent],
        config: AgentConfig,
        first_round_of_run: bool,
    ) -> None:
        self.caller = caller
        self.state = state
        self.report = report
        self.agents = agents
        self.config = config
        self.first = first_round_of_run
        self.work = RoundWork()
        self.pm = find(agents, StaffRole.PROJECT_MANAGER)
        self.controller = find(agents, StaffRole.CONTROLLER)
        self.risk = find(agents, StaffRole.RISK_MANAGER)
        self.reserve = config.limits.decision_reserve_usd

    def run(self) -> RoundWork:
        self.work.mode, self.work.mode_reason = self.triage()
        if self.work.mode == "full":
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
                reserve=self.reserve,
            )
        except BudgetExceeded as exc:
            if exc.scope == "run":
                raise
            return "light", "round budget too low for triage"
        if sub is None:
            return "light", "triage failed"
        return sub.mode, sub.reason

    # ------------------------------------------------------------------ proposals

    def proposals(self) -> None:
        limits = self.config.limits
        for agent in self.agents:
            try:
                sub, errors = self.caller.call(
                    agent=agent,
                    stage="proposals",
                    task=PROPOSALS_TASK.format(
                        round=self.state.current_round,
                        searches=limits.max_web_searches_per_agent,
                        fetches=limits.max_web_fetches_per_agent,
                    ),
                    submission=ProposalsSubmission,
                    tool_name="submit_proposals",
                    tool_description="Submit your proposals, questions and concerns.",
                    effort=self.config.effort.proposals,
                    web=True,
                    reserve=self.reserve,
                    validate=lambda s, a=agent: self._check_sources(s, a),
                )
            except BudgetExceeded as exc:
                if exc.scope == "run":
                    raise
                self.work.notes.append(
                    f"proposals stopped before {agent.staff_id}: round budget reserved for "
                    "the decision"
                )
                return
            if sub is None:
                continue
            if errors:  # still citing sources it never retrieved: none of it is used
                self.work.notes.append(
                    f"proposals from {agent.staff_id} dropped after the retry: {'; '.join(errors)}"
                )
                continue
            for proposal in sub.proposals:
                ref = f"{agent.staff_id}/{proposal.id}"
                while ref in self.work.proposals:
                    ref += "'"
                self.work.proposals[ref] = proposal
                self.work.figures += figures_in_claims(proposal.figures, agent.staff_id)
            self.work.questions += [(agent.staff_id, q) for q in sub.questions]
            self.work.concerns += [(agent.staff_id, c) for c in sub.concerns]

    def _check_sources(self, sub: ProposalsSubmission, agent: Agent) -> list[str]:
        uses: list[FigureUse] = []
        for proposal in sub.proposals:
            uses += figures_in_claims(proposal.figures, agent.staff_id)
            for decision in proposal.decisions:
                uses += figures_in_decision(decision, agent.staff_id)
        return unknown_sources(uses, self.caller.registry)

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
            self.work.discussion.append(
                DiscussionEntry(
                    "risk",
                    self.risk.staff_id,
                    agent_of(reply.proposal_ref),
                    reply.proposal_ref,
                    reply.argument,
                    reply.stance,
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
                if c.proposal_ref not in self.work.proposals:
                    problems.append(f"{c.proposal_ref!r} is not a proposal ref")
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
            meta={"exchange": exchange, "proposal_refs": list(self.work.proposals)},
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
                self.work.discussion.append(
                    DiscussionEntry(
                        "reply", agent_id, self.pm.staff_id, r.proposal_ref, r.argument, r.stance
                    )
                )
        return True

    # ------------------------------------------------------------------ decision

    def _validate_decisions(self, sub: DecisionSubmission) -> list[str]:
        uses: list[FigureUse] = []
        for item in sub.decisions:
            uses += figures_in_decision(item.decision, self.pm.staff_id if self.pm else "")
        errors = unknown_sources(uses, self.caller.registry)
        _, _, rejected = apply_decisions(self.state, [i.decision for i in sub.decisions])
        errors += [f"decision #{o.index} ({o.action}): {o.detail}" for o in rejected]
        return errors

    def decide(self) -> list[DecisionItem]:
        if self.pm is None:
            self.work.notes.append("no project manager employed: no decisions this round")
            return []
        light = self.work.mode == "light"
        questions = "\n".join(f"- {a}: {q}" for a, q in self.work.questions) or "(none)"
        task = (
            LIGHT_DECISION_TASK.format(round=self.state.current_round, reason=self.work.mode_reason)
            if light
            else DECISION_TASK.format(
                round=self.state.current_round,
                proposals=self._digest(),
                discussion=self._discussion_text(),
                questions=questions,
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
        self.work.submission = sub
        for r in sub.rejected:
            proposal = self.work.proposals.get(r.proposal_ref)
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
                    )
                )
            else:
                uses_ok.append(item)
        return uses_ok

    # ------------------------------------------------------------------ review

    def _commitment_eur(self, item: DecisionItem, items: list[DecisionItem]) -> float | None:
        d = item.decision
        if d.action == "order_machine":
            specs = {s.id: s for s in self.state.machine_catalog}
            for other in items:
                if other.decision.action == "add_machine_spec":
                    specs[other.decision.spec.id] = other.decision.spec
            spec = specs.get(d.spec_id)
            return spec.price_eur.value if spec else None
        if d.action == "add_buffer":
            return d.buffer.price_eur.value if d.buffer.price_eur else None
        if d.action == "add_building":
            return d.building.price_eur.value if d.building.price_eur else None
        if d.action == "order_utility_unit":
            return d.unit.price_eur.value
        if d.action == "hire":
            hours = d.hours_per_month or monthly_hours()
            rounds_left = TOTAL_ROUNDS - self.state.current_round + 1
            return hourly_rate_eur(ROLE_WAGE_CLASS[d.role]) * hours * rounds_left
        return None

    def review(self, items: list[DecisionItem]) -> list[DecisionItem]:
        spending = [i for i, it in enumerate(items) if it.decision.action in SPENDING_ACTIONS]
        if not spending:
            return items
        rejected: dict[int, str] = {}
        if self.controller is None:
            rejected = {i: "no controller employed to approve spending" for i in spending}
        else:
            rejected = self._controller_review(items, spending)
        final = []
        for index, item in enumerate(items):
            if index in rejected:
                self.work.rejected.append(
                    RejectedItem(
                        "controller",
                        rejected[index],
                        item.decision.action,
                        dump_decision(item.decision),
                        item.proposed_by,
                    )
                )
            else:
                final.append(item)
        return final

    def _controller_review(self, items: list[DecisionItem], spending: list[int]) -> dict[int, str]:
        assert self.controller is not None
        budget = self.state.ledger.capex_budget
        committed = self.state.committed_capex_eur()
        budget_text = (
            f"EUR {budget.budget_eur.value:,.0f}; committed EUR {committed:,.0f}; free to "
            f"commit EUR {budget.budget_eur.value - committed:,.0f}"
        )
        lines = []
        for i in spending:
            amount = self._commitment_eur(items[i], items)
            cost = f"EUR {amount:,.0f}" if amount is not None else "unknown"
            lines.append(
                f"- [{i}] {json.dumps(dump_decision(items[i].decision))} -> {cost}; "
                f"why: {items[i].rationale}"
            )

        def check(sub: ReviewSubmission) -> list[str]:
            missing = sorted(set(spending) - {item.index for item in sub.items})
            return [f"review every index; missing {missing}"] if missing else []

        try:
            sub, _ = self.caller.call(
                agent=self.controller,
                stage="review",
                task=REVIEW_TASK.format(
                    round=self.state.current_round, budget=budget_text, items="\n".join(lines)
                ),
                submission=ReviewSubmission,
                tool_name="submit_review",
                tool_description="Submit approve/reject with a reason for every index.",
                effort=self.config.effort.review,
                meta={"spending": spending},
                validate=check,
            )
        except BudgetExceeded:
            return {i: "not approved: no budget left for the controller's review" for i in spending}
        if sub is None:
            return {i: "not approved: the controller's review failed" for i in spending}
        decided = {item.index: item for item in sub.items}
        rejected = {}
        for i in spending:
            item = decided.get(i)
            if item is None:
                rejected[i] = "not reviewed by the controller"
            elif not item.approve:
                rejected[i] = item.reason
        return rejected
