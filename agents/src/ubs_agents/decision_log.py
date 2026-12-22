"""The structured decision log: one row per round with what the team decided and why,
for the web GUI's log view (``ubs-sim export-web`` copies the rows).

Every text an agent wrote is kept as written (``original``, English) with its translation
in the log language where the month log has one (``translated``). The rows are written at
the end of each round from the month log's material (``from_round``). ``backfill`` builds
them for runs saved before the table existed, from the rows those runs did save (the
decisions, the agents' answers in the messages, the sources, the round records): no API
calls. Both go through ``assemble``, so a backfilled row matches a live one.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

from ubs_agents.estimates import ReserveItem, open_reserves
from ubs_agents.monthlog import Material
from ubs_agents.research_catalog import ResearchCatalog
from ubs_agents.retro import campaign_overview, cap_points, check_numbers, retro_campaign
from ubs_agents.schemas import FigureClaim, RetroSubmission
from ubs_agents.sources import (
    FigureUse,
    RetrievedSource,
    SourceRegistry,
    figures_in_claims,
    figures_in_decision,
    normalize,
)
from ubs_agents.stages import agent_of, canonical_ref, dump_decision, resolve_ref
from ubs_agents.store.base import Store
from ubs_agents.store.records import (
    DecisionLogRecord,
    DecisionRecord,
    MessageRecord,
    RunRecord,
)
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim import FactoryState
from ubs_sim.engine import RoundReport
from ubs_sim.engine.decisions import Decision

FORMAT_VERSION = 1
MATERIAL_MARK = "# Material (JSON)\n"  # where the month log's task puts its material

# ---------------------------------------------------------------------- the row


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Text(_Row):
    original: str
    translated: str | None = None  # in the log language; None: not translated


class ControllerView(_Row):
    approve: bool
    reason: Text


class SteeringAnswer(_Row):
    answer: Literal["approve", "reject"]
    reason: str
    timed_out: bool = False  # no answer within the time limit: the controller stood


class AlternativeEntry(_Row):
    option: Text
    why_not: Text


class AssumptionEntry(_Row):
    assumption: Text
    would_change_if: Text


class DecisionEntry(_Row):
    seq: int  # the decision's seq in the decisions table
    action: str
    payload: dict[str, Any]
    proposed_by: list[str]
    detail: str | None  # the simulator's description of what it did
    rationale: Text
    controller: ControllerView | None = None
    price: dict[str, Any] | None = None  # the price Figure (a new spec: its list price)
    steering: SteeringAnswer | None = None
    alternatives: list[AlternativeEntry] = []
    key_assumption: AssumptionEntry | None = None


class ProposalEntry(_Row):
    ref: str
    title: str
    rationale: str
    decisions: list[dict[str, Any]]
    est_cost_eur: float | None = None


class RejectionEntry(_Row):
    seq: int
    by: Literal["project_manager", "controller", "validation", "simulator"]
    action: str | None
    payload: dict[str, Any]
    proposed_by: list[str]
    reason: Text
    proposal: ProposalEntry | None = None  # a whole proposal the project manager rejected
    price: dict[str, Any] | None = None
    steering: SteeringAnswer | None = None
    alternatives: list[AlternativeEntry] = []
    key_assumption: AssumptionEntry | None = None


class SteeringEntry(_Row):
    key: str | None
    payload: dict[str, Any]
    project_manager: Text
    controller: Text
    deadline: dict[str, Any] | None = None
    commitment_eur: float | None = None
    reserve_eur: float | None = None
    free_after_reserve_eur: float | None = None
    answer: Literal["approve", "reject"] | None = None
    reason: str = ""
    timed_out: bool = False  # no answer within the time limit: the controller stood


class PositionEntry(_Row):
    agent: str
    position: Text


class DisagreementEntry(_Row):
    index: int
    topic: Text
    positions: list[PositionEntry]
    outcome: Text
    winner: str | None
    why: Text


class SourceRef(_Row):
    url: str
    title: str | None = None


class ResearchEntry(_Row):
    task_id: str
    agent: str
    stage: str | None = None
    for_order: str | None = None
    equipment: bool = False
    status: str
    what: Text
    why: Text
    result: Text
    queries: list[str] = []
    sources: list[SourceRef] = []


class EstimateEntry(_Row):
    name: str
    value: float
    unit: str | None = None
    interval: list[float] | None = None
    confidence: str | None = None
    rationale: Text
    agent: str


class SourceUse(_Row):
    used_for: str  # a figure's name, or "research R1"
    agent: str
    value: float | None = None  # the figure's value (None for a research task)
    unit: str | None = None


class SourceEntry(_Row):
    url: str
    title: str | None = None
    uses: list[SourceUse]


class UbsQuestionEntry(_Row):
    id: str | None = None  # Q-xxx in the questions file; None: left out of the log
    new: bool = False
    question: Text
    estimate: Text
    affects: list[str] = []


class ReviewEntry(_Row):
    expected: Text
    happened: Text
    assumptions: Text
    adjust: Text


class ReserveEntry(_Row):
    """A reserve the controller holds at the end of the round for an order at an
    estimated price (SPEC.md#agent-team), until its price is final."""

    kind: str  # machine, buffer, building or utility
    id: str
    price_eur: float
    confidence: str
    share: float
    reserve_eur: float


class RetroEntry(_Row):
    campaign: int
    round: int
    file: str  # relative to the run directory
    went_well: list[Text]
    do_differently: list[Text]
    learned: list[Text]
    # Per list and point: numbers more than 10 % from the simulator's campaign overview
    flags: dict[str, list[list[str]]] = {}


class DecisionLog(_Row):
    format_version: int = FORMAT_VERSION
    round: int
    language: str
    mode: str | None = None
    mode_reason: str | None = None
    cost_usd: float | None = None
    summary: str | None = None
    last_round_review: ReviewEntry | None = None
    decisions: list[DecisionEntry] = []
    rejections: list[RejectionEntry] = []
    steering: list[SteeringEntry] = []
    disagreements: list[DisagreementEntry] = []
    research: list[ResearchEntry] = []
    estimates: list[EstimateEntry] = []
    sources: list[SourceEntry] = []
    ubs_questions: list[UbsQuestionEntry] = []
    retro: RetroEntry | None = None
    reserves: list[ReserveEntry] = []


# ---------------------------------------------------------------------- assembly


def _t(original: Any, translated: Any = None) -> Text:
    text = "" if original is None else str(original)
    other = translated if isinstance(translated, str) and translated.strip() else None
    return Text(original=text, translated=other if other != text else None)


def _by_index(items: list[dict[str, Any]] | None) -> dict[int, dict[str, Any]]:
    return {i["index"]: i for i in items or [] if isinstance(i.get("index"), int)}


def _choices(
    d: dict[str, Any], translated: dict[str, Any] | None
) -> tuple[list[AlternativeEntry], AssumptionEntry | None]:
    alts_da = (translated or {}).get("alternatives") or []
    alternatives = [
        AlternativeEntry(
            option=_t(a["option"], alts_da[i]["option"] if i < len(alts_da) else None),
            why_not=_t(a["why_not"], alts_da[i]["why_not"] if i < len(alts_da) else None),
        )
        for i, a in enumerate(d.get("alternatives") or [])
    ]
    key = d.get("key_assumption")
    key_da = (translated or {}).get("key_assumption") or {}
    assumption = (
        AssumptionEntry(
            assumption=_t(key["assumption"], key_da.get("assumption")),
            would_change_if=_t(key["would_change_if"], key_da.get("would_change_if")),
        )
        if key
        else None
    )
    return alternatives, assumption


def _steering_answer(value: dict[str, Any] | None) -> SteeringAnswer | None:
    return SteeringAnswer(**value) if value else None


def assemble(
    *,
    round_: int,
    language: str,
    material: dict[str, Any],
    story: dict[str, Any] | None,
    titles: dict[str, str | None],
    ubs: list[dict[str, Any]],
    mode: str | None,
    mode_reason: str | None,
    cost_usd: float | None,
    reserves: list[ReserveItem] | None = None,
) -> DecisionLog:
    """The row from the month log's material (as a dict) and its translations.

    ``ubs`` holds the team's questions for UBS as the log wrote them: index (in the
    material), id, new, and the translated question, estimate and affects. ``reserves``
    are the controller's open reserves after the round (``open_reserves`` of its state).
    """
    story = story or {}
    why = {i["index"]: i["text"] for i in story.get("decision_rationales") or []}
    reasons = {i["index"]: i["text"] for i in story.get("rejection_reasons") or []}
    est = {i["index"]: i["text"] for i in story.get("estimate_rationales") or []}
    ctrl = {i["index"]: i["text"] for i in story.get("controller_reasons") or []}
    choices = _by_index(story.get("decision_choices"))
    steering_da = _by_index(story.get("steering"))
    research_da = {r["task_id"]: r for r in story.get("research") or []}
    disagreements_da = _by_index(story.get("disagreements"))

    decisions = []
    for d in material.get("decisions", []):
        alternatives, key = _choices(d, choices.get(d["index"]))
        c = d.get("controller")
        decisions.append(
            DecisionEntry(
                seq=d["seq"],
                action=d["action"],
                payload=d["payload"],
                proposed_by=d["refs"],
                detail=d["text"],
                rationale=_t(d["rationale"], why.get(d["index"])),
                controller=(
                    ControllerView(
                        approve=c["approve"], reason=_t(c["reason"], ctrl.get(d["index"]))
                    )
                    if c
                    else None
                ),
                price=d.get("price"),
                steering=_steering_answer(d.get("steering")),
                alternatives=alternatives,
                key_assumption=key,
            )
        )

    rejections = []
    for r in material.get("rejections", []):
        alternatives, key = _choices(r, None)
        proposal = r.get("proposal")
        rejections.append(
            RejectionEntry(
                seq=r["seq"],
                by=r["by"],
                action=None if r["action"] in ("-", None) else r["action"],
                payload=r["payload"],
                proposed_by=r["refs"],
                reason=_t(r["reason"], reasons.get(r["index"])),
                proposal=ProposalEntry(**proposal) if proposal else None,
                price=r.get("price"),
                steering=_steering_answer(r.get("steering")),
                alternatives=alternatives,
                key_assumption=key,
            )
        )

    steering = []
    for s in material.get("steering", []):
        da = steering_da.get(s["index"], {})
        steering.append(
            SteeringEntry(
                key=s.get("key"),
                payload=s.get("payload") or {},
                project_manager=_t(s["project_manager"], da.get("project_manager")),
                controller=_t(s["controller"], da.get("controller")),
                deadline=s.get("deadline"),
                commitment_eur=s.get("cost"),
                reserve_eur=s.get("reserve"),
                free_after_reserve_eur=s.get("free"),
                answer=s.get("answer"),
                reason=s.get("reason") or "",
                timed_out=bool(s.get("timed_out")),
            )
        )

    disagreements = []
    for d in material.get("disagreements", []):
        da = disagreements_da.get(d["index"], {})
        positions_da = {p.get("agent"): p.get("text") for p in da.get("positions") or []}
        disagreements.append(
            DisagreementEntry(
                index=d["index"],
                topic=_t(d["topic"], da.get("topic")),
                positions=[
                    PositionEntry(
                        agent=p["agent"], position=_t(p["position"], positions_da.get(p["agent"]))
                    )
                    for p in d["positions"]
                ],
                outcome=_t(d["outcome"], da.get("outcome")),
                winner=d.get("winner"),
                why=_t(d["why"], da.get("why")),
            )
        )

    research = []
    for r in material.get("research", []):
        da = research_da.get(r["task_id"], {})
        research.append(
            ResearchEntry(
                task_id=r["task_id"],
                agent=r["agent"],
                stage=r.get("stage"),
                for_order=r.get("for_order"),
                equipment=bool(r.get("equipment")),
                status=r["status"],
                what=_t(r["what"], da.get("what")),
                why=_t(r["why"], da.get("why")),
                result=_t(r.get("findings") or r.get("reason") or "", da.get("result")),
                queries=list(r.get("queries") or []),
                sources=[SourceRef(url=u, title=titles.get(u)) for u in r.get("sources") or []],
            )
        )

    estimates = [
        EstimateEntry(
            name=e["name"],
            value=e["value"],
            unit=e.get("unit"),
            interval=e.get("interval"),
            confidence=e.get("confidence"),
            rationale=_t(e["rationale"], est.get(e["index"])),
            agent=e["agent"],
        )
        for e in material.get("estimates", [])
    ]

    by_url: dict[str, list[SourceUse]] = {}
    for s in material.get("sources", []):
        by_url.setdefault(s["url"], []).append(
            SourceUse(
                used_for=s["used_for"], agent=s["agent"], value=s.get("value"), unit=s.get("unit")
            )
        )
    sources = [
        SourceEntry(url=url, title=titles.get(url), uses=uses)
        for url, uses in sorted(by_url.items())
    ]

    written = {u["index"]: u for u in ubs}
    ubs_questions = []
    for q in material.get("ubs_questions", []):
        w = written.get(q["index"], {})
        ubs_questions.append(
            UbsQuestionEntry(
                id=w.get("id"),
                new=bool(w.get("new")),
                question=_t(q["question"], w.get("question")),
                estimate=_t(q["estimate"], w.get("estimate")),
                affects=list(w.get("affects") or []),
            )
        )

    review = material.get("review")
    review_da = story.get("last_round_review") or {}
    retro = material.get("retro")
    retro_da = story.get("retro") or {}

    def retro_list(key: str) -> list[Text]:
        da = retro_da.get(key) or []
        return [_t(x, da[i] if i < len(da) else None) for i, x in enumerate(retro[key])]

    return DecisionLog(
        round=round_,
        language=language,
        mode=mode,
        mode_reason=mode_reason,
        cost_usd=cost_usd,
        summary=story.get("summary") or None,
        last_round_review=(
            ReviewEntry(
                **{
                    k: _t(review.get(k, ""), review_da.get(k))
                    for k in ("expected", "happened", "assumptions", "adjust")
                }
            )
            if review
            else None
        ),
        decisions=decisions,
        rejections=rejections,
        steering=steering,
        disagreements=disagreements,
        research=research,
        estimates=estimates,
        sources=sources,
        ubs_questions=ubs_questions,
        retro=(
            RetroEntry(
                campaign=retro["campaign"],
                round=retro["round"],
                file=retro["file"],
                went_well=retro_list("went_well"),
                do_differently=retro_list("do_differently"),
                learned=retro_list("learned"),
                flags=retro.get("flags") or {},
            )
            if retro
            else None
        ),
        reserves=[reserve_entry(x) for x in reserves or []],
    )


def reserve_entry(item: ReserveItem) -> ReserveEntry:
    return ReserveEntry(
        kind=item.kind,
        id=item.element_id,
        price_eur=item.price_eur,
        confidence=item.confidence,
        share=item.share,
        reserve_eur=round(item.reserve_eur, 2),
    )


def material_dict(material: Material) -> dict[str, Any]:
    """The material as plain JSON data (the steering deadlines become dicts)."""
    data = asdict(material)
    for s in data["steering"]:
        deadline = s.get("deadline")
        if isinstance(deadline, dict):
            s["deadline"] = {**deadline, "slack": _slack(deadline)}
    return json.loads(json.dumps(data, default=str))


def _slack(deadline: dict[str, Any]) -> int:
    latest = deadline.get("latest")
    if latest is None:
        return int(deadline["need_round"]) - int(deadline["ready_if_now"])
    return int(latest) - int(deadline["now"])


def ubs_rows(ubs: list[tuple[Any, Any, bool]]) -> list[dict[str, Any]]:
    """The orchestrator's (translated item, questions-file entry, new) as plain rows."""
    return [
        {
            "index": item.index,
            "id": entry.id if entry is not None else None,
            "new": new,
            "question": item.question,
            "estimate": item.estimate,
            "affects": list(item.affects),
        }
        for item, entry, new in ubs
    ]


def record(run_id: str, log: DecisionLog) -> DecisionLogRecord:
    return DecisionLogRecord(run_id=run_id, round=log.round, data=log.model_dump(mode="json"))


# ---------------------------------------------------------------------- reading back


def summary_lines(data: dict[str, Any]) -> list[str]:
    """One line per decision and rejection of a stored row (the look back, the retro)."""
    lines = []
    for d in data.get("decisions", []):
        line = f"applied: {d['action']} {_short(d['payload'])}"
        key = d.get("key_assumption")
        if key:
            line += (
                f" | rested on: {key['assumption']['original']}"
                f" | would change if: {key['would_change_if']['original']}"
            )
        else:
            line += f" | why: {d['rationale']['original'][:200]}"
        lines.append(line)
    for r in data.get("rejections", []):
        by = r["by"].replace("_", " ")
        lines.append(f"rejected by {by}: {r['action'] or '-'} {_short(r['payload'])}")
    return lines


def _short(payload: dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in payload.items() if k != "action"})[:160]


def round_summary(store: Store, run_id: str, round_: int) -> list[str] | None:
    """A stored round's decisions, one line each; None if the round has no rows."""
    rows = store.list_decision_logs(run_id, round_)
    if rows:
        return summary_lines(rows[-1].data)
    records = store.list_decisions(run_id, round_)
    if not records and store.get_round(run_id, round_) is None:
        return None
    return [f"{r.status.replace('_', ' ')}: {r.action or '-'} {_short(r.payload)}" for r in records]


def disagreement_lines(store: Store, run_id: str, rounds: range) -> list[str]:
    lines = []
    for r in rounds:
        for row in store.list_decision_logs(run_id, r)[-1:]:
            for d in row.data.get("disagreements", []):
                lines.append(
                    f"round {r}: {d['topic']['original']} -> {d.get('winner') or 'no winner'}: "
                    f"{d['why']['original']}"
                )
    return lines


# ---------------------------------------------------------------------- backfill


def _used(messages: list[MessageRecord], stage: str, agent: str | None = None) -> dict | None:
    """The submission a stage's last call returned, as the call did: the last attempt's,
    or the first one's when the retry failed outright; None when it did not parse."""
    rows = [m for m in messages if m.stage == stage and (agent is None or m.agent_id == agent)]
    if not rows:
        return None
    last = rows[-1]
    if "error" in last.content:
        if last.attempt > 1 and len(rows) > 1:
            earlier = rows[-2].content.get("submission")
            return earlier if isinstance(earlier, dict) else None
        return None
    sub = last.content.get("submission")
    return sub if isinstance(sub, dict) else None


def _calls(messages: list[MessageRecord], stage: str) -> list[dict]:
    """Every call of a stage (one per agent and call), with the submission it returned."""
    out = []
    by_agent: dict[str, list[MessageRecord]] = {}
    for m in messages:
        if m.stage != stage:
            continue
        if m.attempt == 1 and by_agent.get(m.agent_id):
            sub = _used(by_agent[m.agent_id], stage)
            if sub is not None:
                out.append({"agent": m.agent_id, "submission": sub})
            by_agent[m.agent_id] = []
        by_agent.setdefault(m.agent_id, []).append(m)
    for agent, rows in by_agent.items():
        sub = _used(rows, stage) if rows else None
        if sub is not None:
            out.append({"agent": agent, "submission": sub})
    return out


_DECISION = TypeAdapter(Decision)


def _decision(payload: dict[str, Any]) -> Any | None:
    try:
        return _DECISION.validate_python(payload)
    except ValueError:
        return None


def _key(payload: dict[str, Any]) -> str:
    """A decision's payload in a form that compares equal however it was dumped."""
    decision = _decision(payload)
    data = dump_decision(decision) if decision is not None else _drop_none(payload)
    return json.dumps(data, sort_keys=True)


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_none(v) for v in value]
    return value


def _figure_dict(figure: Any) -> dict[str, Any] | None:
    if figure is None:
        return None
    if isinstance(figure, dict):
        return _drop_none(figure)
    return figure.model_dump(mode="json", exclude_none=True)


def _price(
    payload: dict[str, Any], specs: dict[str, dict[str, Any]], state: FactoryState | None
) -> dict[str, Any] | None:
    action = payload.get("action")
    if action == "add_machine_spec":
        return _figure_dict(payload["spec"].get("price_eur"))
    if action == "order_machine":
        spec = specs.get(payload.get("spec_id", ""))
        if spec is not None:
            return _figure_dict(spec.get("price_eur"))
        if state is not None:
            known = next((s for s in state.machine_catalog if s.id == payload.get("spec_id")), None)
            return _figure_dict(known.price_eur) if known else None
        return None
    for key in ("buffer", "building", "unit"):
        if action in ("add_buffer", "add_building", "order_utility_unit") and key in payload:
            return _figure_dict(payload[key].get("price_eur"))
    return None


def _material_json(messages: list[MessageRecord]) -> dict[str, Any]:
    """The material the month log's summarizer was given (in its first attempt's task)."""
    for m in messages:
        task = m.content.get("task") if m.stage == "log" else None
        if isinstance(task, str) and MATERIAL_MARK in task:
            try:
                return json.loads(task.rsplit(MATERIAL_MARK, 1)[1])
            except ValueError:
                return {}
    return {}


def _review_map(messages: list[MessageRecord]) -> dict[str, dict[str, Any]]:
    """The controller's assessments by decision payload key."""
    sub = _used(messages, "review")
    task = next(
        (m.content.get("task") for m in messages if m.stage == "review" and m.attempt == 1), None
    )
    if not sub or not isinstance(task, str):
        return {}
    payloads: dict[int, str] = {}
    for line in task.splitlines():
        if not line.startswith("- ["):
            continue
        index, _, rest = line[3:].partition("] ")
        body = rest.split(" -> ", 1)[0]
        try:
            payloads[int(index)] = _key(json.loads(body))
        except ValueError:
            continue
    out = {}
    for item in sub.get("items", []):
        key = payloads.get(item.get("index"))
        if key is not None and key not in out:
            out[key] = {"approve": bool(item.get("approve")), "reason": item.get("reason", "")}
    return out


def _steering_answers(run_dir: Path, round_: int) -> dict[str, dict[str, Any]]:
    """The steering committee's answers in this round, by the order's id."""
    folder = run_dir / "steering"
    out = {}
    for suffix in (".answer.json", ".timeout.json"):
        paths = sorted(folder.glob(f"r{round_:02d}-*{suffix}")) if folder.exists() else []
        for path in paths:
            name = path.name[len(f"r{round_:02d}-") : -len(suffix)]
            data = json.loads(path.read_text(encoding="utf-8"))
            out[name] = {
                "answer": data["answer"],
                "reason": data.get("reason", ""),
                "timed_out": suffix == ".timeout.json",
            }
    return out


def _order_name(payload: dict[str, Any]) -> str | None:
    if payload.get("machine_id"):
        return payload["machine_id"]
    for key in ("unit", "buffer", "building"):
        if isinstance(payload.get(key), dict) and payload[key].get("id"):
            return payload[key]["id"]
    return None


class _Items:
    """The project manager's decision items of a round, matched to rows by payload."""

    def __init__(self, sub: dict[str, Any] | None) -> None:
        self.items = list((sub or {}).get("decisions") or [])
        self.used: set[int] = set()

    def take(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        key = _key(payload)
        for i, item in enumerate(self.items):
            if i not in self.used and _key(item.get("decision") or {}) == key:
                self.used.add(i)
                return item
        return None


def _figures(
    calls: list[dict[str, Any]], items: list[dict[str, Any]], invalid: set[str]
) -> list[FigureUse]:
    """The round's figures as the team round recorded them: the proposals' claims, then
    the decided items' numbers (the ones validation did not drop)."""
    uses: list[FigureUse] = []
    for call in calls:
        for proposal in call["submission"].get("proposals") or []:
            claims = []
            for c in proposal.get("figures") or []:
                try:
                    claims.append(FigureClaim.model_validate(c))
                except ValueError:
                    continue
            uses += figures_in_claims(claims, call["agent"])
    for item in items:
        payload = item.get("decision") or {}
        if _key(payload) in invalid:
            continue
        decision = _decision(payload)
        if decision is None:
            continue
        refs = item.get("proposed_by") or []
        owner = agent_of(refs[0]) if refs else "S-PM"
        uses += figures_in_decision(decision, owner)
    return uses


def _rebuild(
    run: RunRecord,
    round_: int,
    messages: list[MessageRecord],
    decisions: list[DecisionRecord],
    report: RoundReport,
    state: FactoryState | None,
    run_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The round's material and translations, rebuilt from its saved rows."""
    story = _used(messages, "log")
    given = _material_json(messages)
    pm_sub = _used(messages, "decision")
    items = _Items(pm_sub)
    reviews = _review_map(messages)
    answers = _steering_answers(run_dir, round_)
    accepted = {d.index: d.detail for d in report.accepted_decisions}
    rows = sorted(decisions, key=lambda d: d.seq)
    specs = {
        r.payload["spec"]["id"]: r.payload["spec"]
        for r in rows
        if r.action == "add_machine_spec" and isinstance(r.payload.get("spec"), dict)
    }
    invalid = {_key(r.payload) for r in rows if r.status == "rejected_by_validation"}

    def steering_for(payload: dict[str, Any]) -> dict[str, Any] | None:
        name = _order_name(payload)
        return answers.get(name) if name else None

    def choices(item: dict[str, Any] | None) -> dict[str, Any]:
        if not item:
            return {"alternatives": [], "key_assumption": None}
        return {
            "alternatives": [
                {"option": a.get("option", ""), "why_not": a.get("why_not", "")}
                for a in item.get("alternatives") or []
            ],
            "key_assumption": item.get("key_assumption"),
        }

    material: dict[str, Any] = {"decisions": [], "rejections": []}
    proposals = {
        f"{call['agent']}/{p.get('id')}": p
        for call in _calls(messages, "proposals")
        for p in call["submission"].get("proposals") or []
    }

    def refs(row: DecisionRecord) -> list[str]:
        return [canonical_ref(x, proposals) for x in row.proposed_by]

    sim_rejected = []
    for row in rows:
        if row.status == "rejected_by_simulator":
            sim_rejected.append(row)
            continue
        if row.status != "applied":
            continue
        item = items.take(row.payload)
        review = reviews.get(_key(row.payload))
        material["decisions"].append(
            {
                "index": len(material["decisions"]),
                "text": accepted.get(row.seq) or json.dumps(row.payload),
                "rationale": row.reason,
                "seq": row.seq,
                "action": row.action,
                "payload": row.payload,
                "refs": refs(row),
                "controller": review,
                "price": _price(row.payload, specs, state),
                "steering": steering_for(row.payload),
                **choices(item),
            }
        )
    for row in rows:
        if not row.status.startswith("rejected_by_") or row.status == "rejected_by_simulator":
            continue
        by = row.status.removeprefix("rejected_by_")
        ref = row.payload.get("proposal_ref")
        found = resolve_ref(ref, proposals) if by == "project_manager" and ref else None
        proposal = None
        if found is not None:  # "S-OT/P2 (U-EXT-2)" names S-OT/P2
            ref = found
            p = proposals[ref]
            proposal = {
                "ref": ref,
                "title": p.get("title", ""),
                "rationale": p.get("rationale", ""),
                "decisions": [_drop_none(d) for d in p.get("decisions") or []],
                "est_cost_eur": p.get("est_cost_eur"),
            }
        item = None if by == "project_manager" else items.take(row.payload)
        action = row.action
        if not action and proposal:  # as the round names it once it finds the proposal
            action = ",".join(str(d.get("action")) for d in proposal["decisions"]) or None
        material["rejections"].append(
            {
                "index": len(material["rejections"]),
                "by": by,
                "action": action or "-",
                "reason": row.reason,
                "seq": row.seq,
                "payload": {**row.payload, "proposal_ref": ref} if found else row.payload,
                "refs": refs(row),
                "proposal": proposal,
                "price": _price(row.payload, specs, state) if by != "project_manager" else None,
                "steering": steering_for(row.payload) if by != "project_manager" else None,
                **choices(item),
            }
        )
    for row in sim_rejected:
        item = items.take(row.payload)
        material["rejections"].append(
            {
                "index": len(material["rejections"]),
                "by": "simulator",
                "action": row.action,
                "reason": row.reason,
                "seq": row.seq,
                "payload": row.payload,
                "refs": refs(row),
                "proposal": None,
                "price": _price(row.payload, specs, state),
                "steering": steering_for(row.payload),
                **choices(item),
            }
        )

    material["steering"] = [
        {
            "index": s.get("index", i),
            "project_manager": s.get("project_manager", ""),
            "controller": s.get("controller", ""),
        }
        for i, s in enumerate(given.get("steering") or [])
    ]
    material["disagreements"] = [
        {"index": i, **_drop_none(d)}
        for i, d in enumerate((pm_sub or {}).get("disagreements") or [])
    ]
    for d in material["disagreements"]:
        d.setdefault("winner", None)

    # Research: the tasks as the summarizer got them, with the plan's and the results'
    # fields it did not get.
    plan = {t.get("id"): t for t in (_used(messages, "research_plan") or {}).get("tasks") or []}
    results: dict[str, dict[str, Any]] = {}
    for call in _calls(messages, "proposals"):
        for res in call["submission"].get("research") or []:
            results[res.get("task_id")] = res  # a task researched again: the last result
    material["research"] = []
    for r in given.get("research") or []:
        task = plan.get(r["task_id"], {})
        res = results.get(r["task_id"], {})
        usable = r.get("status") in ("found", "partial")
        used = list(dict.fromkeys([*(res.get("sources") or []), *(res.get("datasheets") or [])]))
        material["research"].append(
            {
                "task_id": r["task_id"],
                "agent": task.get("agent", ""),
                "what": r.get("what", ""),
                "why": r.get("why", ""),
                "status": r.get("status", ""),
                "findings": r.get("findings") or "",
                "reason": r.get("nothing_found_reason"),
                "sources": used if usable else [],
                "queries": list(res.get("queries") or []),
                "stage": task.get("stage"),
                "for_order": task.get("for_order"),
                "equipment": bool(task.get("equipment")),
            }
        )

    # Figures: the summarizer's list (index, name, rationale), with the numbers from the
    # answers the figures came from.
    figures = _figures(_calls(messages, "proposals"), items.items, invalid)
    found = {(f.name, f.estimate): f for f in reversed(figures) if f.estimate}
    listed = given.get("estimates")
    if listed is None:  # no log call: the list as the month log's material makes it
        listed = []
        for f in figures:
            pair = (f.name, f.estimate)
            if (
                not f.source
                and f.estimate
                and pair not in {(x["figure"], x["text"]) for x in listed}
            ):
                listed.append({"index": len(listed), "figure": f.name, "text": f.estimate})
    material["estimates"] = []
    for e in listed:
        f = found.get((e["figure"], e["text"]))
        if f is None:
            continue
        material["estimates"].append(
            {
                "index": e["index"],
                "name": f.name,
                "value": f.value,
                "unit": f.unit,
                "interval": list(f.interval) if f.interval else None,
                "confidence": f.confidence,
                "rationale": f.estimate,
                "agent": f.agent_id,
            }
        )
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for f in figures:
        if f.source and f.source.startswith("http"):
            seen.setdefault(
                (f.source, f.name),
                {
                    "url": f.source,
                    "used_for": f.name,
                    "agent": f.agent_id,
                    "value": f.value,
                    "unit": f.unit,
                },
            )
    for r in material["research"]:
        for url in r["sources"]:
            seen.setdefault(
                (url, r["task_id"]),
                {"url": url, "used_for": f"research {r['task_id']}", "agent": r["agent"]},
            )
    material["sources"] = list(seen.values())
    material["ubs_questions"] = list(given.get("ubs_questions") or [])

    review = (pm_sub or {}).get("last_round_review")
    material["review"] = review if review and round_ > 1 else None
    material["retro"] = None
    campaign = retro_campaign(round_)
    retro_sub = _used(messages, "retro")
    if campaign is not None and retro_sub is not None:
        capped, _ = cap_points(
            RetroSubmission.model_validate(retro_sub),
            int((run.config.get("limits") or {}).get("retro_max_points", 10)),
        )
        material["retro"] = {
            "campaign": campaign,
            "round": round_,
            "file": f"log/retro_campaign_{campaign}.md",
            **capped.model_dump(include={"went_well", "do_differently", "learned"}),
        }
    return material, story


def _ubs_backfill(
    run_id: str, round_: int, story: dict[str, Any] | None, questions: QuestionsFile | None
) -> list[dict[str, Any]]:
    rows = []
    asked = f"kørsel `{run_id}`, runde {round_}"
    for q in (story or {}).get("ubs_questions") or []:
        entry = questions.find(q.get("question", "")) if questions else None
        rows.append(
            {
                "index": q.get("index"),
                "id": entry.id if entry else None,
                "new": bool(entry and entry.asked == asked),
                "question": q.get("question"),
                "estimate": q.get("estimate"),
                "affects": list(q.get("affects") or []),
            }
        )
    return rows


def stored_registry(store: Store, run_id: str, catalog: ResearchCatalog | None) -> SourceRegistry:
    """The run's sources as the orchestrator registers them (for their titles)."""
    registry = SourceRegistry()
    for row in store.list_sources(run_id):
        registry.retrieved.setdefault(
            normalize(row.url),
            RetrievedSource(row.url, row.title, row.kind, row.round, row.agent_id),
        )
    for entry in catalog.entries.values() if catalog else []:
        registry.add_catalog(entry.url, entry.title, entry.round, entry.agent_id)
    return registry


def _retro_flags(
    store: Store, run_id: str, round_: int, retro: dict[str, Any]
) -> dict[str, list[list[str]]]:
    """The retro's numbers checked against the campaign overview, as in the live run."""
    reports = [
        RoundReport.model_validate(row.report)
        for x in range(1, round_ + 1)
        if (row := store.get_report(run_id, x)) is not None
    ]
    try:
        after = store.load_state(run_id, round_)
    except (OSError, ValueError):
        after = None
    sub = RetroSubmission(**{k: retro[k] for k in ("went_well", "do_differently", "learned")})
    return check_numbers(sub, campaign_overview(retro["campaign"], reports, after))


def backfill(
    store: Store,
    run_id: str,
    runs_dir: Path,
    registry: SourceRegistry | None = None,
    questions: QuestionsFile | None = None,
) -> list[DecisionLog]:
    """The decision log of every saved round of a run, rebuilt from its rows."""
    run = store.get_run(run_id)
    if run is None:
        raise ValueError(f"unknown run {run_id!r}")
    run_dir = Path(runs_dir) / run_id
    if registry is None:
        registry = stored_registry(store, run_id, None)
    messages = store.list_messages(run_id)
    decisions = store.list_decisions(run_id)
    logs = []
    last = run.last_completed_round or 0
    for r in range(run.start_round, last + 1):
        report_row = store.get_report(run_id, r)
        round_row = store.get_round(run_id, r)
        if report_row is None or round_row is None:
            continue
        report = RoundReport.model_validate(report_row.report)
        try:
            state = (
                store.load_state(run_id, r - 1)
                if r > run.start_round
                else FactoryState.load(Path(run.scenario))
            )
        except (OSError, ValueError):
            state = None
        msgs = [m for m in messages if m.round == r]
        shares = run.config.get("estimate_reserve")
        try:
            after = store.load_state(run_id, r) if shares else None
        except (OSError, ValueError):
            after = None
        material, story = _rebuild(
            run, r, msgs, [d for d in decisions if d.round == r], report, state, run_dir
        )
        if material["retro"] is not None:
            material["retro"]["flags"] = _retro_flags(store, run_id, r, material["retro"])
        urls = {u for x in material["research"] for u in x["sources"]}
        urls |= {s["url"] for s in material["sources"]}
        logs.append(
            assemble(
                round_=r,
                language=run.log_language,
                material=material,
                story=story,
                titles={u: registry.title(u) for u in urls},
                ubs=_ubs_backfill(run_id, r, story, questions),
                mode=round_row.mode,
                mode_reason=round_row.mode_reason,
                cost_usd=round_row.cost_usd,
                reserves=open_reserves(after, shares) if after is not None and shares else None,
            )
        )
    return logs
