"""The month log: what the team decided and why, one markdown file per round.

Decisions, rejections, sources, estimates, staff, the report and costs come straight
from structured data. Only the questions, disagreements and summary are written by
the summarizer model, in the log language.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.schemas import DisagreementText, LogNarrative
from ubs_agents.sources import RetrievedSource, SourceRegistry
from ubs_agents.stages import RoundWork, dump_decision
from ubs_agents.store.records import (
    DecisionRecord,
    LogEntryRecord,
    MessageRecord,
    SourceRecord,
)
from ubs_sim import FactoryState
from ubs_sim.calendar import year_month
from ubs_sim.engine import RoundReport
from ubs_sim.enums import StaffRole

SECTIONS = (
    "decisions",
    "rejected",
    "questions",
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
        "questions": "Undringer og åbne spørgsmål",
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
        "hired": "Ansat",
        "fired": "Fratrådt",
        "consultant_hours": "Konsulenttimer",
        "retrieved": "Hentede kilder i runden: {n}.",
        "notes": "Noter",
        "r_tons": "Råvare færdigpilleret (kampagnemål): {t:,.0f} t",
        "r_raw": "Råvare ankommet {a:,.0f} t · venter {w:,.0f} t · afskrevet {o:,.0f} t",
        "r_sold": "Solgt {s:,.0f} t ({u:,.0f} units) · cost per unit {c}",
        "r_bottleneck": "Flaskehals: {b} · lots i spiretest {h} · blokerede timer {k:,.0f}",
        "r_budget": "Budget tilbage {left} · bundet {committed} · opex {opex} · capex {capex}",
        "r_i45": "Industri 4.5-krav opfyldt: {n}/7",
        "r_events": "Hændelser: {e}",
    },
    "en": {
        "title": "Month log: round {round} ({month}, year {year})",
        "meta": "Run `{run}` · {mode} round ({reason}) · cost ${cost:.2f}",
        "full": "full",
        "light": "light",
        "summary": "In short",
        "decisions": "Decisions",
        "rejected": "Rejected decisions",
        "questions": "Open questions",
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
        "hired": "Hired",
        "fired": "Left",
        "consultant_hours": "Consultant hours",
        "retrieved": "Sources retrieved this round: {n}.",
        "notes": "Notes",
        "r_tons": "Raw seed finished in pelleting (campaign measure): {t:,.0f} t",
        "r_raw": "Raw arrived {a:,.0f} t · waiting {w:,.0f} t · written off {o:,.0f} t",
        "r_sold": "Sold {s:,.0f} t ({u:,.0f} units) · cost per unit {c}",
        "r_bottleneck": "Bottleneck: {b} · lots in germination hold {h} · blocked hours {k:,.0f}",
        "r_budget": "Budget left {left} · committed {committed} · opex {opex} · capex {capex}",
        "r_i45": "Industry 4.5 requirements met: {n}/7",
        "r_events": "Events: {e}",
    },
}

MONTHS = {
    "da": "januar februar marts april maj juni juli august september oktober november december",
    "en": "January February March April May June July August September October November December",
}

LOG_SYSTEM = "You write the monthly log of a factory project team for its management."

LOG_TASK = """# Write the log's narrative for round {round}, in {language}
Open questions and concerns raised this round (JSON):
{questions}

Discussion and disagreements (JSON):
{disagreements}

Decisions and rejections (JSON):
{decisions}

Write in {language}:
- `questions`: the questions and wonderings the team could not answer, one per item.
- `disagreements`: one item per real disagreement: who meant what, who won and why.
- `summary`: three to five sentences on what the team did this month and why.
{glossary}
Do not invent anything that is not in the material. Call submit_log."""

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


def _cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ").strip()


def _eur(value: float) -> str:
    return f"EUR {value:,.0f}"


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _decision_text(item_decision: Any) -> str:
    return json.dumps(dump_decision(item_decision), ensure_ascii=False)


def narrative(caller: AgentCaller, work: RoundWork, language: str) -> LogNarrative:
    """The written parts of the log, or a plain version if the call is not possible."""
    sub = work.submission
    questions = [f"{a}: {q}" for a, q in work.questions]
    questions += [f"{a} (concern): {c}" for a, c in work.concerns]
    questions += [f"project manager: {q}" for q in (sub.open_questions if sub else [])]
    disagreements = [d.model_dump() for d in sub.disagreements] if sub else []
    discussion = [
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
    decisions = {
        "decided": [_decision_text(i.decision) for i in work.final],
        "rejected": [{"by": r.by, "action": r.action, "reason": r.reason} for r in work.rejected],
    }
    if not (questions or disagreements or discussion or work.final or work.rejected):
        return LogNarrative(summary="")
    try:
        result, errors = caller.call(
            agent=None,
            stage="log",
            task=LOG_TASK.format(
                round=caller.round,
                language=LANGUAGE_NAMES[language],
                glossary=GLOSSARY[language],
                questions=json.dumps(questions, ensure_ascii=False),
                disagreements=json.dumps(
                    {"disagreements": disagreements, "discussion": discussion},
                    ensure_ascii=False,
                ),
                decisions=json.dumps(decisions, ensure_ascii=False),
            ),
            submission=LogNarrative,
            tool_name="submit_log",
            tool_description="Submit the log narrative.",
            effort=caller.config.effort.summarizer,
            system=(LOG_SYSTEM,),
            include_briefing=False,
            meta={"questions": questions, "disagreements": disagreements},
        )
    except BudgetExceeded:
        result, errors = None, ["budget"]
    if result is not None and not errors:
        return result
    return LogNarrative(  # untranslated fallback, straight from the material
        questions=questions,
        disagreements=[
            DisagreementText(
                topic=d["topic"],
                text=f"{d['outcome']} ({d.get('winner') or '-'}: {d['why']})",
            )
            for d in disagreements
        ],
        summary="",
    )


def render(
    *,
    run_id: str,
    round_: int,
    language: str,
    work: RoundWork,
    report: RoundReport,
    state_before: FactoryState,
    story: LogNarrative,
    messages: list[MessageRecord],
    registry: SourceRegistry,
    new_sources: list[RetrievedSource],
) -> tuple[str, list[LogEntryRecord], list[DecisionRecord], list[SourceRecord]]:
    """Markdown for the round, plus the rows for log_entries, decisions and sources."""
    t = LABELS[language]
    year, month = year_month(round_)
    cost = sum(m.cost_usd for m in messages)
    accepted = {d.index: d.detail for d in report.accepted_decisions}
    sim_rejected = {d.index: d.detail for d in report.rejected_decisions}
    sections: dict[str, str] = {}

    # Decisions
    rows = [
        [
            i + 1,
            accepted.get(i) or _decision_text(item.decision),
            ", ".join(item.proposed_by),
            item.rationale,
        ]
        for i, item in enumerate(work.final)
        if i not in sim_rejected
    ]
    sections["decisions"] = (
        _table(["#", t["col_decision"], t["col_by"], t["col_why"]], rows) if rows else t["none"]
    )

    # Rejected (project manager, controller, validation, simulator)
    rejected_rows = [
        [t[f"by_{r.by}"], r.action or "-", ", ".join(r.proposed_by), r.reason]
        for r in work.rejected
    ]
    rejected_rows += [
        [
            t["by_simulator"],
            work.final[i].decision.action,
            ", ".join(work.final[i].proposed_by),
            detail,
        ]
        for i, detail in sim_rejected.items()
        if i < len(work.final)
    ]
    sections["rejected"] = (
        _table(
            [t["col_rejected_by"], t["col_decision"], t["col_by"], t["col_reason"]], rejected_rows
        )
        if rejected_rows
        else t["none"]
    )

    sections["questions"] = "\n".join(f"- {q}" for q in story.questions) or t["none"]
    sections["disagreements"] = (
        "\n".join(f"- **{d.topic}**: {d.text}" for d in story.disagreements) or t["none"]
    )

    # Sources and estimates (deduplicated)
    cited: dict[tuple[str, str], list[str]] = {}
    estimates: dict[tuple[str, str], list[Any]] = {}
    for f in work.figures:
        if f.source:
            if f.source.startswith("http"):  # SPEC.md# references are game rules, not sources
                cited.setdefault((f.source, f.name), [f.source, f.name, f.agent_id])
        elif f.estimate:
            unit = f" {f.unit}" if f.unit else ""
            estimates.setdefault(
                (f.name, f.estimate), [f.name, f"{f.value:g}{unit}", f.estimate, f.agent_id]
            )
    source_rows = [
        [f"[{registry.title(url) or url}]({url})" if url.startswith("http") else url, used, agent]
        for url, used, agent in cited.values()
    ]
    sections["sources"] = (
        (_table([t["col_url"], t["col_used_for"], t["col_agent"]], source_rows) + "\n\n")
        if source_rows
        else ""
    ) + t["retrieved"].format(n=len(new_sources))
    sections["estimates"] = (
        _table(
            [t["col_figure"], t["col_value"], t["col_why"], t["col_agent"]],
            list(estimates.values()),
        )
        if estimates
        else t["none"]
    )

    # Staff: hires, departures and consultant hours
    staff_lines = []
    for i, item in enumerate(work.final):
        if i in sim_rejected:
            continue
        d = item.decision
        if d.action == "hire":
            extra = f", {d.hours_per_month:g} h/md, {d.specialty}" if d.hours_per_month else ""
            staff_lines.append(f"- {t['hired']}: {d.staff_id} ({d.role.value}{extra})")
        elif d.action == "fire":
            staff_lines.append(f"- {t['fired']}: {d.staff_id}")
    for s in state_before.staff:
        if s.role is StaffRole.CONSULTANT and s.employed_in(round_):
            staff_lines.append(
                f"- {t['consultant_hours']}: {s.id} ({s.specialty or '-'}) "
                f"{s.hours_per_month or 0:g} h, {_eur(s.monthly_cost_eur(round_))}"
            )
    sections["staff"] = "\n".join(staff_lines) or t["none"]

    # Report summary
    e = report.economics
    events = defaultdict(int)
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
            t["r_i45"].format(n=report.industry45_met),
            t["r_events"].format(
                e=", ".join(f"{k} x{n}" for k, n in sorted(events.items())) or "-"
            ),
        )
    )

    # Costs per agent
    per_agent: dict[str, list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    for m in messages:
        row = per_agent[m.agent_id]
        row[0] += 1
        row[1] += m.input_tokens + m.cache_read_tokens + m.cache_write_tokens
        row[2] += m.output_tokens
        row[3] += m.web_search_requests
        row[4] += m.cost_usd
    cost_rows = [
        [agent, int(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", int(r[3]), f"{r[4]:.3f}"]
        for agent, r in per_agent.items()
    ]
    totals = [sum(r[k] for r in per_agent.values()) for k in range(5)]
    cost_rows.append(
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
        cost_rows,
    )

    # Markdown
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
    for url, name in cited:
        used_for[url].append(name)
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
