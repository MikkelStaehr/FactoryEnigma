"""The month log: what the team decided and why, one markdown file per round.

1. ``gather`` collects the round's material from structured data, with fixed indexes.
2. ``narrative`` has the summarizer model write the free-text parts in the log
   language: the open questions (at most N, prioritized, no duplicates, none the SPEC
   or the briefing answers), the team's new questions for UBS with their estimates and
   the model values they affect, disagreements, a summary, and translations of
   rationales, reasons, estimates and research results.
3. ``render`` builds the markdown and the database rows. Decisions, sources, numbers,
   staff, the report and costs always come from the material, never from the model.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.scenario_values import ScenarioValue, format_number
from ubs_agents.schemas import DisagreementText, LogNarrative, UbsQuestionText
from ubs_agents.sources import RetrievedSource, SourceRegistry
from ubs_agents.stages import RoundWork, dump_decision
from ubs_agents.store.records import (
    DecisionRecord,
    LogEntryRecord,
    MessageRecord,
    SourceRecord,
)
from ubs_agents.ubs_questions import Question
from ubs_sim import FactoryState
from ubs_sim.calendar import year_month
from ubs_sim.engine import RoundReport
from ubs_sim.enums import StaffRole

SECTIONS = (
    "decisions",
    "rejected",
    "steering",
    "research",
    "questions",
    "ubs_questions",
    "disagreements",
    "sources",
    "estimates",
    "staff",
    "report",
    "costs",
)

LABELS: dict[str, dict[str, str]] = {
    "da": {
        "title": "Månedslog: runde {round} ({month} år {year})",
        "meta": "Kørsel `{run}` · {mode} runde ({reason}) · omkostning ${cost:.2f}",
        "full": "fuld",
        "light": "let",
        "summary": "Kort fortalt",
        "decisions": "Beslutninger",
        "rejected": "Afviste beslutninger",
        "steering": "Styregruppen",
        "col_order": "Bestilling",
        "col_pm": "Projektleder",
        "col_controller": "Controller",
        "col_deadline": "Frist og luft",
        "col_budget": "Budget",
        "col_committee": "Styregruppen",
        "ans_approve": "godkendt",
        "ans_reject": "afvist",
        "ans_none": "ikke forelagt (--no-escalation): controllerens afvisning står",
        "deadline": (
            "klar senest r{need} ({what}); seneste bestilling {latest}; luft {slack} "
            "runde(r); bestilt nu: klar r{ready}"
        ),
        "budget": "binder {cost}, reserve {reserve}; frit efter reserven før: {free}",
        "what_campaign": "C{c} starter",
        "what_legacy": "gammel linje stopper",
        "what_supply": "forsyning til bestilte maskiner",
        "research": "Research",
        "questions": "Undringer og åbne spørgsmål",
        "ubs_questions": "Spørgsmål til UBS",
        "disagreements": "Uenigheder",
        "sources": "Kilder",
        "estimates": "Estimater",
        "staff": "Personale",
        "report": "Runderapport",
        "costs": "Omkostninger",
        "none": "Ingen.",
        "col_decision": "Beslutning",
        "col_by": "Foreslået af",
        "col_why": "Begrundelse",
        "col_rejected_by": "Afvist af",
        "col_reason": "Begrundelse",
        "col_task": "Opgave",
        "col_what": "Hvad",
        "col_status": "Status",
        "col_result": "Resultat",
        "col_queries": "Søgt efter",
        "col_interval": "Interval",
        "col_confidence": "Sikkerhed",
        "col_url": "Kilde",
        "col_used_for": "Brugt til",
        "col_agent": "Agent",
        "col_figure": "Tal",
        "col_value": "Værdi",
        "col_calls": "Kald",
        "col_in": "Tokens ind",
        "col_out": "Tokens ud",
        "col_searches": "Søgninger",
        "col_usd": "USD",
        "total": "I alt",
        "by_project_manager": "projektleder",
        "by_controller": "controller",
        "by_validation": "validering",
        "by_simulator": "simulator",
        "st_found": "fundet",
        "st_partial": "delvist",
        "st_nothing_found": "intet fundet",
        "st_not_done": "ikke udført",
        "conf_low": "lav",
        "conf_medium": "middel",
        "conf_high": "høj",
        "no_research": "Ingen research-opgaver i runden.",
        "ubs_added": "Nye spørgsmål tilføjet til {file}: {n}.",
        "ubs_estimate": "Estimat imens",
        "ubs_affects": "Påvirker",
        "ubs_known": "står allerede som {id}",
        "r_reserve": "Reserve for estimerede priser {held} · frit efter reserven {free}",
        "hired": "Ansat",
        "fired": "Fratrådt",
        "consultant_hours": "Konsulenttimer",
        "retrieved": "Hentede kilder i runden: {n}.",
        "notes": "Noter",
        "r_tons": "Råvare færdigpilleret (kampagnemål): {t:,.0f} t",
        "r_raw": "Råvare ankommet {a:,.0f} t · venter {w:,.0f} t · tabt {o:,.0f} t",
        "r_sold": "Solgt {s:,.0f} t ({u:,.0f} units) · cost per unit {c}",
        "r_bottleneck": "Flaskehals: {b} · lots i spiretest {h} · blokerede timer {k:,.0f}",
        "r_budget": "Budget tilbage {left} · bundet {committed} · opex {opex} · capex {capex}",
        "r_i45": "Industri 4.5-krav opfyldt: {n}/7",
        "r_events": "Hændelser: {e}",
        "r_quality": (
            "Kvalitet: spireevne solgt {sold} · på lager {stock} · procestab {out:,.1f} t · "
            "udbytte til pillering {yld} (loft {cap}) · "
            "stoppet under salgsminimum ({minimum:g} %): {stopped}"
        ),
        "r_stopped": "efter {stage} {lots} lots, {raw:,.1f} t, {eur}",
    },
    "en": {
        "title": "Month log: round {round} ({month}, year {year})",
        "meta": "Run `{run}` · {mode} round ({reason}) · cost ${cost:.2f}",
        "full": "full",
        "light": "light",
        "summary": "In short",
        "decisions": "Decisions",
        "rejected": "Rejected decisions",
        "steering": "Steering committee",
        "col_order": "Order",
        "col_pm": "Project manager",
        "col_controller": "Controller",
        "col_deadline": "Deadline and slack",
        "col_budget": "Budget",
        "col_committee": "Steering committee",
        "ans_approve": "approved",
        "ans_reject": "rejected",
        "ans_none": "not asked (--no-escalation): the controller's rejection stands",
        "deadline": (
            "ready by r{need} ({what}); last order round {latest}; slack {slack} "
            "round(s); ordered now: ready r{ready}"
        ),
        "budget": "commits {cost}, reserve {reserve}; free after the reserve before: {free}",
        "what_campaign": "C{c} starts",
        "what_legacy": "legacy line stops",
        "what_supply": "supply for ordered machines",
        "research": "Research",
        "questions": "Open questions",
        "ubs_questions": "Questions for UBS",
        "disagreements": "Disagreements",
        "sources": "Sources",
        "estimates": "Estimates",
        "staff": "Staff",
        "report": "Round report",
        "costs": "Costs",
        "none": "None.",
        "col_decision": "Decision",
        "col_by": "Proposed by",
        "col_why": "Rationale",
        "col_rejected_by": "Rejected by",
        "col_reason": "Reason",
        "col_task": "Task",
        "col_what": "What",
        "col_status": "Status",
        "col_result": "Result",
        "col_queries": "Searched for",
        "col_interval": "Interval",
        "col_confidence": "Confidence",
        "col_url": "Source",
        "col_used_for": "Used for",
        "col_agent": "Agent",
        "col_figure": "Figure",
        "col_value": "Value",
        "col_calls": "Calls",
        "col_in": "Tokens in",
        "col_out": "Tokens out",
        "col_searches": "Searches",
        "col_usd": "USD",
        "total": "Total",
        "by_project_manager": "project manager",
        "by_controller": "controller",
        "by_validation": "validation",
        "by_simulator": "simulator",
        "st_found": "found",
        "st_partial": "partial",
        "st_nothing_found": "nothing found",
        "st_not_done": "not done",
        "conf_low": "low",
        "conf_medium": "medium",
        "conf_high": "high",
        "no_research": "No research tasks this round.",
        "ubs_added": "New questions added to {file}: {n}.",
        "ubs_estimate": "Estimate meanwhile",
        "ubs_affects": "Affects",
        "ubs_known": "already listed as {id}",
        "r_reserve": "Reserve for estimated prices {held} · free after the reserve {free}",
        "hired": "Hired",
        "fired": "Left",
        "consultant_hours": "Consultant hours",
        "retrieved": "Sources retrieved this round: {n}.",
        "notes": "Notes",
        "r_tons": "Raw seed finished in pelleting (campaign measure): {t:,.0f} t",
        "r_raw": "Raw arrived {a:,.0f} t · waiting {w:,.0f} t · lost {o:,.0f} t",
        "r_sold": "Sold {s:,.0f} t ({u:,.0f} units) · cost per unit {c}",
        "r_bottleneck": "Bottleneck: {b} · lots in germination hold {h} · blocked hours {k:,.0f}",
        "r_budget": "Budget left {left} · committed {committed} · opex {opex} · capex {capex}",
        "r_i45": "Industry 4.5 requirements met: {n}/7",
        "r_events": "Events: {e}",
        "r_quality": (
            "Quality: germination sold {sold} · in stock {stock} · process loss {out:,.1f} t · "
            "yield to pelleting {yld} (cap {cap}) · "
            "stopped under the sales minimum ({minimum:g} %): {stopped}"
        ),
        "r_stopped": "after {stage} {lots} lots, {raw:,.1f} t, {eur}",
    },
}

MONTHS = {
    "da": "januar februar marts april maj juni juli august september oktober november december",
    "en": "January February March April May June July August September October November December",
}

LANGUAGE_NAMES = {"da": "Danish", "en": "English"}

GLOSSARY = {
    "da": (
        "Use UBS's Danish terms: cleaning/calibration = rensning/kalibrering, grinding = "
        "slibning, steeping = steeping, pelleting = pillering, coating = coating, packing = "
        "pakning, palletizing = palletering, germination test = spiretest, germination hold = "
        "spiretest-hold, raw seed = råvare, lot = lot, legacy line = gammel linje, removal = "
        "fjernelse, campaign = kampagne, buffer = buffer, write-off = afskrivning."
    ),
    "en": "",
}

LOG_SYSTEM = "You write the monthly log of a factory project team for its management."

LOG_TASK = """# Write the month log's written parts for round {round}, in {language}
{glossary}
The material is JSON below, after the SPEC and the briefing the team had.
- `questions`: at most {max_questions} of the team's open questions, most important first.
  Merge duplicates and near-duplicates into one. Leave out every question the SPEC or the
  briefing already answers.
- `ubs_questions`: the team's new questions for UBS (material `ubs_questions`, keep the
  index). Translate the question, phrased for UBS, and the team's estimate. Leave out
  those the SPEC or the briefing already answers, and those that ask the same as one of
  the questions already in the UBS list below. `affects`: the paths (from the model
  values below) of the numbers UBS's answer would change; empty if it changes none.
- `disagreements`: one item per real disagreement: who meant what, who won and why.
- `decision_rationales`, `rejection_reasons`, `estimate_rationales`: translate each item's
  text, keeping its index; be concise.
- `research`: for each task id, translate what, why and the result (findings, or why
  nothing was found); be concise.
- `steering`: for each item (keep the index), translate the project manager's and the
  controller's reasons; be concise.
- `summary`: three to five sentences on what the team did this month and why.
Do not invent anything that is not in the material. Call submit_log.

# SPEC (compressed)
{spec}

# Briefing
{briefing}

# Questions already in the UBS list
{existing}

# Model values (path = value)
{values}

# Material (JSON)
{material}"""


def _cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ").strip()


def _eur(value: float) -> str:
    return f"EUR {value:,.0f}"


def _num(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f} %"


def _share(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}".replace("%", " %")


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = _norm(item)
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


# ---------------------------------------------------------------------- material


@dataclass
class Material:
    decisions: list[dict[str, Any]] = field(default_factory=list)
    rejections: list[dict[str, Any]] = field(default_factory=list)
    estimates: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    research: list[dict[str, Any]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    ubs_questions: list[dict[str, Any]] = field(default_factory=list)
    disagreements: list[dict[str, Any]] = field(default_factory=list)
    discussion: list[dict[str, Any]] = field(default_factory=list)
    steering: list[dict[str, Any]] = field(default_factory=list)

    def for_model(self) -> dict[str, Any]:
        """What the summarizer needs: the texts to translate and prioritize."""
        return {
            "decisions": [
                {"index": d["index"], "decision": d["text"], "text": d["rationale"]}
                for d in self.decisions
            ],
            "rejections": [
                {"index": r["index"], "by": r["by"], "text": r["reason"]} for r in self.rejections
            ],
            "estimates": [
                {"index": e["index"], "figure": e["name"], "text": e["rationale"]}
                for e in self.estimates
            ],
            "research": [
                {
                    "task_id": r["task_id"],
                    "what": r["what"],
                    "why": r["why"],
                    "status": r["status"],
                    "findings": r["findings"],
                    "nothing_found_reason": r["reason"],
                }
                for r in self.research
            ],
            "questions": self.questions,
            "ubs_questions": self.ubs_questions,
            "disagreements": self.disagreements,
            "discussion": self.discussion,
            "steering": [
                {
                    "index": s["index"],
                    "project_manager": s["project_manager"],
                    "controller": s["controller"],
                }
                for s in self.steering
            ],
        }


def gather(work: RoundWork, report: RoundReport) -> Material:
    m = Material()
    accepted = {d.index: d.detail for d in report.accepted_decisions}
    sim_rejected = {d.index: d.detail for d in report.rejected_decisions}
    for i, item in enumerate(work.final):
        if i in sim_rejected:
            continue
        m.decisions.append(
            {
                "index": len(m.decisions),
                "text": accepted.get(i) or json.dumps(dump_decision(item.decision)),
                "proposed_by": ", ".join(item.proposed_by),
                "rationale": item.rationale,
                "seq": i,
            }
        )
    for e in work.escalations:
        m.steering.append(
            {
                "index": len(m.steering),
                "order": json.dumps(dump_decision(e.item.decision)),
                "project_manager": e.item.rationale,
                "controller": e.controller_reason,
                "deadline": e.deadline,
                "cost": e.commitment_eur,
                "reserve": e.reserve_eur,
                "free": e.free_after_reserve_eur,
                "answer": e.answer,
                "reason": e.reason,
            }
        )
    for r in work.rejected:
        m.rejections.append(
            {
                "index": len(m.rejections),
                "by": r.by,
                "action": r.action or "-",
                "proposed_by": ", ".join(r.proposed_by),
                "reason": r.reason,
            }
        )
    for i, detail in sim_rejected.items():
        if i < len(work.final):
            item = work.final[i]
            m.rejections.append(
                {
                    "index": len(m.rejections),
                    "by": "simulator",
                    "action": item.decision.action,
                    "proposed_by": ", ".join(item.proposed_by),
                    "reason": detail,
                }
            )
    seen_estimates: set[tuple[str, str]] = set()
    seen_sources: dict[tuple[str, str], dict[str, Any]] = {}
    for f in work.figures:
        if f.source:
            if f.source.startswith("http"):  # SPEC.md# references are rules, not sources
                seen_sources.setdefault(
                    (f.source, f.name), {"url": f.source, "used_for": f.name, "agent": f.agent_id}
                )
        elif f.estimate and (f.name, f.estimate) not in seen_estimates:
            seen_estimates.add((f.name, f.estimate))
            unit = f" {f.unit}" if f.unit else ""
            m.estimates.append(
                {
                    "index": len(m.estimates),
                    "name": f.name,
                    "value": f"{_num(f.value)}{unit}",
                    "interval": (
                        f"{_num(f.interval[0])}-{_num(f.interval[1])}{unit}" if f.interval else "-"
                    ),
                    "confidence": f.confidence,
                    "rationale": f.estimate,
                    "agent": f.agent_id,
                }
            )
    for o in work.research:
        result = o.result
        usable = result is not None and o.status in ("found", "partial")
        used = list(dict.fromkeys([*result.sources, *result.datasheets])) if result else []
        for url in used if usable else []:
            seen_sources.setdefault(
                (url, o.task.id),
                {"url": url, "used_for": f"research {o.task.id}", "agent": o.task.agent},
            )
        m.research.append(
            {
                "task_id": o.task.id,
                "agent": o.task.agent,
                "what": o.task.what,
                "why": o.task.why,
                "status": o.status,
                "findings": result.findings if result else "",
                "reason": (result.nothing_found_reason if result else None) or o.note,
                "sources": used if usable else [],
                "queries": result.queries if result else [],
                "searches": o.searches,
            }
        )
    m.sources = list(seen_sources.values())
    sub = work.submission
    raw_questions = [q for _, q in work.questions] + [c for _, c in work.concerns]
    raw_questions += sub.open_questions if sub else []
    m.questions = dedupe(raw_questions)
    m.ubs_questions = [
        {"index": i, "question": q.question, "estimate": q.estimate}
        for i, q in enumerate(sub.ubs_questions if sub else [])
    ]
    m.disagreements = [d.model_dump() for d in sub.disagreements] if sub else []
    m.discussion = [
        {
            "kind": e.kind,
            "from": e.from_agent,
            "to": e.to_agent,
            "ref": e.proposal_ref,
            "stance": e.stance,
            "text": e.text,
        }
        for e in work.discussion
    ]
    return m


# ---------------------------------------------------------------------- narrative


def _fallback(material: Material, max_questions: int) -> LogNarrative:
    """Untranslated, straight from the material (no model available)."""
    return LogNarrative(
        questions=material.questions[:max_questions],
        ubs_questions=[UbsQuestionText(**q) for q in material.ubs_questions],
        disagreements=[
            DisagreementText(
                topic=d["topic"], text=f"{d['outcome']} ({d.get('winner') or '-'}: {d['why']})"
            )
            for d in material.disagreements
        ],
    )


def narrative(
    caller: AgentCaller,
    material: Material,
    language: str,
    max_questions: int,
    existing: list[str] | None = None,
    values: dict[str, ScenarioValue] | None = None,
) -> LogNarrative:
    payload = material.for_model()
    if not any(payload.values()):
        return LogNarrative()
    task_ids = {r["task_id"] for r in material.research}
    values = values or {}
    n_ubs = len(material.ubs_questions)
    n_steering = len(material.steering)

    def check(story: LogNarrative) -> list[str]:
        problems = []
        if len(story.questions) > max_questions:
            problems.append(f"give at most {max_questions} questions, most important first")
        bad_ubs = [q.index for q in story.ubs_questions if not 0 <= q.index < n_ubs]
        if bad_ubs:
            problems.append(f"ubs_questions: unknown indexes {bad_ubs}")
        unknown_paths = sorted({p for q in story.ubs_questions for p in q.affects} - set(values))
        if unknown_paths:
            problems.append(
                f"ubs_questions: {unknown_paths} are not model values; use paths from the list"
            )
        for name, items, size in (
            ("decision_rationales", story.decision_rationales, len(material.decisions)),
            ("rejection_reasons", story.rejection_reasons, len(material.rejections)),
            ("estimate_rationales", story.estimate_rationales, len(material.estimates)),
        ):
            bad = [i.index for i in items if not 0 <= i.index < size]
            if bad:
                problems.append(f"{name}: unknown indexes {bad}")
        bad_steering = [s.index for s in story.steering if not 0 <= s.index < n_steering]
        if bad_steering:
            problems.append(f"steering: unknown indexes {bad_steering}")
        unknown = sorted({r.task_id for r in story.research} - task_ids)
        if unknown:
            problems.append(f"research: unknown task ids {unknown}")
        return problems

    try:
        story, errors = caller.call(
            agent=None,
            stage="log",
            task=LOG_TASK.format(
                round=caller.round,
                language=LANGUAGE_NAMES[language],
                glossary=GLOSSARY[language],
                max_questions=max_questions,
                spec=caller.spec_text,
                briefing=caller.briefing,
                existing="\n".join(f"- {q}" for q in existing or []) or "(none)",
                values="\n".join(
                    f"- {v.path} = {format_number(v.value)} ({v.basis})" for v in values.values()
                )
                or "(none)",
                material=json.dumps(payload, ensure_ascii=False),
            ),
            submission=LogNarrative,
            tool_name="submit_log",
            tool_description="Submit the log's written parts.",
            effort=caller.config.effort.summarizer,
            system=(LOG_SYSTEM,),
            include_briefing=False,
            meta={"material": payload, "max_questions": max_questions},
            validate=check,
        )
    except BudgetExceeded:
        story, errors = None, ["budget"]
    if story is None:
        return _fallback(material, max_questions)
    if errors:  # keep what is usable; the caps below hold whatever the model sent
        story.decision_rationales = [
            i for i in story.decision_rationales if 0 <= i.index < len(material.decisions)
        ]
        story.rejection_reasons = [
            i for i in story.rejection_reasons if 0 <= i.index < len(material.rejections)
        ]
        story.estimate_rationales = [
            i for i in story.estimate_rationales if 0 <= i.index < len(material.estimates)
        ]
        story.research = [r for r in story.research if r.task_id in task_ids]
        story.steering = [s for s in story.steering if 0 <= s.index < n_steering]
        story.ubs_questions = [q for q in story.ubs_questions if 0 <= q.index < n_ubs]
        for q in story.ubs_questions:
            q.affects = [p for p in q.affects if p in values]
    story.questions = dedupe(story.questions)[:max_questions]
    seen: set[str] = set()
    unique = []
    for q in story.ubs_questions:
        key = _norm(q.question)
        if key and key not in seen:
            seen.add(key)
            unique.append(q)
    story.ubs_questions = unique
    return story


# ---------------------------------------------------------------------- render


def _what(what: str, t: dict[str, str]) -> str:
    match = re.fullmatch(r"C(\d+) starts", what)
    if match:
        return t["what_campaign"].format(c=match.group(1))
    if what == "legacy stops":
        return t["what_legacy"]
    return t["what_supply"]


def _steering_section(material: Material, story: LogNarrative, t: dict[str, str]) -> str:
    """The orders the steering committee was asked about, and its answers."""
    if not material.steering:
        return t["none"]
    texts = {s.index: s for s in story.steering}
    rows = []
    for s in material.steering:
        d = s["deadline"]
        translated = texts.get(s["index"])
        rows.append(
            [
                s["order"],
                translated.project_manager if translated else s["project_manager"],
                translated.controller if translated else s["controller"],
                t["deadline"].format(
                    need=d.need_round,
                    what=_what(d.need_what, t),
                    latest=f"r{d.latest}" if d.latest else "-",
                    slack=d.slack,
                    ready=d.ready_if_now,
                ),
                t["budget"].format(
                    cost=_eur(s["cost"]) if s["cost"] is not None else "-",
                    reserve=_eur(s["reserve"]),
                    free=_eur(s["free"]),
                ),
                t[f"ans_{s['answer']}"] if s["answer"] else t["ans_none"],
                s["reason"] or "-",
            ]
        )
    headers = [
        t["col_order"],
        t["col_pm"],
        t["col_controller"],
        t["col_deadline"],
        t["col_budget"],
        t["col_committee"],
        t["col_why"],
    ]
    return _table(headers, rows)


def render(
    *,
    run_id: str,
    round_: int,
    language: str,
    work: RoundWork,
    material: Material,
    report: RoundReport,
    state_before: FactoryState,
    story: LogNarrative,
    messages: list[MessageRecord],
    registry: SourceRegistry,
    new_sources: list[RetrievedSource],
    ubs: list[tuple[UbsQuestionText, Question, bool]],
    ubs_file: str,
    reserve: tuple[float, float],
) -> tuple[str, list[LogEntryRecord], list[DecisionRecord], list[SourceRecord]]:
    """Markdown for the round, plus the rows for log_entries, decisions and sources.

    ``ubs`` holds the team's questions for UBS with their entry in the questions file and
    whether they were new; ``reserve`` is (reserve held for estimated prices, free budget).
    """
    t = LABELS[language]
    year, month = year_month(round_)
    cost = sum(m.cost_usd for m in messages)
    why = {i.index: i.text for i in story.decision_rationales}
    reason = {i.index: i.text for i in story.rejection_reasons}
    est = {i.index: i.text for i in story.estimate_rationales}
    research_text = {r.task_id: r for r in story.research}
    sections: dict[str, str] = {}

    rows = [
        [d["index"] + 1, d["text"], d["proposed_by"], why.get(d["index"], d["rationale"])]
        for d in material.decisions
    ]
    sections["decisions"] = (
        _table(["#", t["col_decision"], t["col_by"], t["col_why"]], rows) if rows else t["none"]
    )

    rows = [
        [t[f"by_{r['by']}"], r["action"], r["proposed_by"], reason.get(r["index"], r["reason"])]
        for r in material.rejections
    ]
    sections["rejected"] = (
        _table([t["col_rejected_by"], t["col_decision"], t["col_by"], t["col_reason"]], rows)
        if rows
        else t["none"]
    )
    sections["steering"] = _steering_section(material, story, t)

    rows = []
    for r in material.research:
        text = research_text.get(r["task_id"])
        result = text.result if text else (r["findings"] or r["reason"] or "-")
        links = ", ".join(f"[{registry.title(u) or u}]({u})" for u in r["sources"]) or "-"
        queries = "; ".join(f"«{q}»" for q in r["queries"]) or "-"
        rows.append(
            [
                r["task_id"],
                r["agent"],
                text.what if text else r["what"],
                text.why if text else r["why"],
                t[f"st_{r['status']}"],
                result,
                queries,
                links,
            ]
        )
    sections["research"] = (
        _table(
            [
                t["col_task"],
                t["col_agent"],
                t["col_what"],
                t["col_why"],
                t["col_status"],
                t["col_result"],
                t["col_queries"],
                t["col_url"],
            ],
            rows,
        )
        if rows
        else t["no_research"]
    )

    sections["questions"] = "\n".join(f"- {q}" for q in story.questions) or t["none"]
    ubs_lines = []
    for text, entry, new in ubs:
        if not new:
            ubs_lines.append(f"- {text.question} ({t['ubs_known'].format(id=entry.id)})")
            continue
        affects = f" *{t['ubs_affects']}:* {entry.affects}." if entry.paths else ""
        ubs_lines.append(
            f"- **{entry.id}** {entry.text} *{t['ubs_estimate']}:* {entry.estimate}{affects}"
        )
    sections["ubs_questions"] = (
        ("\n".join(ubs_lines) or t["none"])
        + "\n\n"
        + t["ubs_added"].format(file=ubs_file, n=sum(1 for _, _, new in ubs if new))
    )
    sections["disagreements"] = (
        "\n".join(f"- **{d.topic}**: {d.text}" for d in story.disagreements) or t["none"]
    )

    rows = [
        [f"[{registry.title(s['url']) or s['url']}]({s['url']})", s["used_for"], s["agent"]]
        for s in material.sources
    ]
    sections["sources"] = (
        (_table([t["col_url"], t["col_used_for"], t["col_agent"]], rows) + "\n\n") if rows else ""
    ) + t["retrieved"].format(n=len(new_sources))

    rows = [
        [
            e["name"],
            e["value"],
            e["interval"],
            t[f"conf_{e['confidence']}"] if e["confidence"] else "-",
            est.get(e["index"], e["rationale"]),
            e["agent"],
        ]
        for e in material.estimates
    ]
    sections["estimates"] = (
        _table(
            [
                t["col_figure"],
                t["col_value"],
                t["col_interval"],
                t["col_confidence"],
                t["col_why"],
                t["col_agent"],
            ],
            rows,
        )
        if rows
        else t["none"]
    )

    staff_lines = []
    for d in material.decisions:
        decision = work.final[d["seq"]].decision
        if decision.action == "hire":
            extra = (
                f", {decision.hours_per_month:g} h/md, {decision.specialty}"
                if decision.hours_per_month
                else ""
            )
            staff_lines.append(
                f"- {t['hired']}: {decision.staff_id} ({decision.role.value}{extra})"
            )
        elif decision.action == "fire":
            staff_lines.append(f"- {t['fired']}: {decision.staff_id}")
    for s in state_before.staff:
        if s.role is StaffRole.CONSULTANT and s.employed_in(round_):
            staff_lines.append(
                f"- {t['consultant_hours']}: {s.id} ({s.specialty or '-'}) "
                f"{s.hours_per_month or 0:g} h, {_eur(s.monthly_cost_eur(round_))}"
            )
    sections["staff"] = "\n".join(staff_lines) or t["none"]

    e = report.economics
    events: dict[str, int] = defaultdict(int)
    for ev in report.events:
        events[ev.kind] += 1
    cpu = "-" if e.cost_per_unit_eur is None else f"EUR {e.cost_per_unit_eur:.2f}"
    sections["report"] = "\n".join(
        f"- {line}"
        for line in (
            t["r_tons"].format(t=report.campaign_tons_raw),
            t["r_raw"].format(
                a=report.raw_arrived_t, w=report.raw_waiting_t, o=report.raw_written_off_t
            ),
            t["r_sold"].format(s=e.tons_sold, u=e.units_sold, c=cpu),
            t["r_bottleneck"].format(
                b=report.bottleneck.value if report.bottleneck else "-",
                h=report.lots_in_hold,
                k=report.blocking_hours,
            ),
            t["r_budget"].format(
                left=_eur(e.capex_budget_remaining_eur),
                committed=_eur(e.committed_capex_eur),
                opex=_eur(e.opex_eur),
                capex=_eur(e.capex_eur),
            ),
            t["r_reserve"].format(held=_eur(reserve[0]), free=_eur(reserve[1] - reserve[0])),
            t["r_i45"].format(n=report.industry45_met),
            t["r_events"].format(
                e=", ".join(f"{k} x{n}" for k, n in sorted(events.items())) or "-"
            ),
            t["r_quality"].format(
                sold=_pct(report.quality.sold_germination_pct),
                stock=_pct(report.quality.stock_germination_pct),
                minimum=report.quality.min_sales_germination_pct,
                out=sum(report.quality.sorted_out_raw_t.values()),
                yld=_share(report.quality.yield_to_pelleting),
                cap=_share(report.quality.yield_cap),
                stopped="; ".join(
                    t["r_stopped"].format(
                        stage=stage.value, lots=s.lots, raw=s.raw_t, eur=_eur(s.eur)
                    )
                    for stage, s in report.quality.stopped.items()
                )
                or "-",
            ),
        )
    )

    per_agent: dict[str, list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    for msg in messages:
        row = per_agent[msg.agent_id]
        row[0] += 1
        row[1] += msg.input_tokens + msg.cache_read_tokens + msg.cache_write_tokens
        row[2] += msg.output_tokens
        row[3] += msg.web_search_requests
        row[4] += msg.cost_usd
    rows = [
        [agent, int(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", int(r[3]), f"{r[4]:.3f}"]
        for agent, r in per_agent.items()
    ]
    totals = [sum(r[k] for r in per_agent.values()) for k in range(5)]
    rows.append(
        [
            t["total"],
            int(totals[0]),
            f"{int(totals[1]):,}",
            f"{int(totals[2]):,}",
            int(totals[3]),
            f"{totals[4]:.3f}",
        ]
    )
    sections["costs"] = _table(
        [
            t["col_agent"],
            t["col_calls"],
            t["col_in"],
            t["col_out"],
            t["col_searches"],
            t["col_usd"],
        ],
        rows,
    )

    month_name = MONTHS[language].split()[month - 1]
    parts = [
        f"# {t['title'].format(round=round_, month=month_name, year=year)}",
        t["meta"].format(run=run_id, mode=t[work.mode], reason=work.mode_reason, cost=cost),
    ]
    if story.summary:
        parts += [f"## {t['summary']}", story.summary]
    for key in SECTIONS:
        parts += [f"## {t[key]}", sections[key]]
    if work.notes:
        parts += [f"## {t['notes']}", "\n".join(f"- {n}" for n in work.notes)]
    markdown = "\n\n".join(parts) + "\n"

    entries = [
        LogEntryRecord(
            run_id=run_id, round=round_, section=key, language=language, content=sections[key]
        )
        for key in SECTIONS
    ]
    if story.summary:
        entries.append(
            LogEntryRecord(
                run_id=run_id,
                round=round_,
                section="summary",
                language=language,
                content=story.summary,
            )
        )

    sim_rejected = {d.index: d.detail for d in report.rejected_decisions}
    decisions = [
        DecisionRecord(
            run_id=run_id,
            round=round_,
            seq=i,
            action=item.decision.action,
            payload=dump_decision(item.decision),
            proposed_by=item.proposed_by,
            status="rejected_by_simulator" if i in sim_rejected else "applied",
            reason=sim_rejected.get(i) or item.rationale,
        )
        for i, item in enumerate(work.final)
    ]
    decisions += [
        DecisionRecord(
            run_id=run_id,
            round=round_,
            seq=len(work.final) + j,
            action=r.action,
            payload=r.payload,
            proposed_by=r.proposed_by,
            status=f"rejected_by_{r.by}",  # type: ignore[arg-type]
            reason=r.reason,
        )
        for j, r in enumerate(work.rejected)
    ]

    used_for: dict[str, list[str]] = defaultdict(list)
    for s in material.sources:
        used_for[s["url"]].append(s["used_for"])
    sources = [
        SourceRecord(
            run_id=run_id,
            round=round_,
            agent_id=s.agent_id,
            url=s.url,
            title=s.title,
            kind=s.kind,
            used_for="; ".join(used_for[s.url]) or None,
        )
        for s in new_sources
    ]
    return markdown, entries, decisions, sources
