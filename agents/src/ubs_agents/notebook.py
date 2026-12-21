"""The team notebook: shared memory across rounds, updated and compressed each round.

Each round the project manager closes plan items that are done or out of date and open
questions that are answered or no longer relevant (in its decision). Those are removed
first; then the summarizer model merges in the round, within the caps on plan items and
open questions, which the code enforces."""

from __future__ import annotations

import json
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.schemas import Notebook
from ubs_agents.stages import RoundWork, dump_decision, notebook_index
from ubs_sim.engine import RoundReport

NOTEBOOK_SYSTEM = (
    "You keep the shared notebook of a factory project team. Write in English, one short "
    "line per item, facts and plans only."
)

NOTEBOOK_TASK = """# Update the team notebook after round {round}
Current notebook (JSON):
{notebook}

This round (JSON):
{digest}

Rewrite the notebook: the plan ahead, open questions, important assumptions and earlier
decisions (newest last, one line each, with the round). The items the project manager
closed this round ("closed" above) are already removed: do not bring them back. Merge
duplicates. At most {max_plan} plan items and {max_questions} open questions, most
important first. No plan item may wait for a supplier quote (there are none in this
simulation). Keep the whole notebook under {words} words.{lessons} Call submit_notebook."""

LESSONS_TASK = """

Lessons: a campaign retro added new lessons this round. Merge and shorten these earlier
lessons into at most {room} items, keeping each item's campaign tag (e.g. "C1 learned:"),
and return them in `lessons` (the new ones are added by the code):
{older}"""


def apply_closures(notebook: Notebook, work: RoundWork) -> tuple[Notebook, list[str]]:
    """The notebook without the items the project manager closed, and what was closed."""
    sub = work.submission
    if sub is None:
        return notebook, []
    closed: list[str] = []
    nb = notebook.model_copy(deep=True)
    for prefix, field, closures in (
        ("P", "plan", sub.close_plan),
        ("O", "open_questions", sub.close_questions),
        ("F", "facts", sub.close_facts),
    ):
        items: list[str] = getattr(notebook, field)
        drop = set()
        for closure in closures:
            index = notebook_index(closure.item, prefix, len(items))
            if index is not None and index not in drop:
                drop.add(index)
                closed.append(f"{prefix}{index + 1} ({closure.reason}): {items[index]}")
        setattr(nb, field, [item for i, item in enumerate(items) if i not in drop])
    return nb, closed


def cap(notebook: Notebook, max_plan: int, max_questions: int) -> Notebook:
    """Keep the first (most important) plan items and open questions within the caps."""
    nb = notebook.model_copy(deep=True)
    nb.plan = nb.plan[:max_plan]
    nb.open_questions = nb.open_questions[:max_questions]
    return nb


def with_known_facts(notebook: Notebook, seeds: list[str], max_facts: int) -> Notebook:
    """The notebook with the agent config's known facts first (always kept), then the
    team's own, within the cap."""
    nb = notebook.model_copy(deep=True)
    own = [f for f in nb.facts if f not in seeds]
    nb.facts = [*seeds, *own][: max(max_facts, len(seeds))]
    return nb


def next_facts(notebook: Notebook, work: RoundWork, seeds: list[str], max_facts: int) -> list[str]:
    """The known facts after the round: the remaining ones plus the project manager's new
    ones, within the cap (new ones beyond it are left out)."""
    added = work.submission.add_facts if work.submission else []
    facts = list(notebook.facts)
    for fact in added:
        if fact.strip() and fact not in facts:
            facts.append(fact.strip())
    return with_known_facts(Notebook(facts=facts), seeds, max_facts).facts


def round_digest(round_: int, work: RoundWork, report: RoundReport) -> dict[str, Any]:
    accepted = {d.index for d in report.accepted_decisions}
    return {
        "round": round_,
        "decisions": [
            f"r{round_}: {item.decision.action} {json.dumps(dump_decision(item.decision))[:200]}"
            for i, item in enumerate(work.final)
            if i in accepted
        ],
        "rejected": [f"{r.by}: {r.action}: {r.reason}" for r in work.rejected],
        "open_questions": (work.submission.open_questions if work.submission else [])
        + [q for _, q in work.questions],
        "plan_notes": work.submission.notebook_notes if work.submission else [],
        "report": {
            "pelleted_raw_t": report.campaign_tons_raw,
            "bottleneck": report.bottleneck.value if report.bottleneck else None,
            "budget_left_eur": report.economics.capex_budget_remaining_eur,
            "events": sorted({e.kind for e in report.events}),
        },
    }


def _fallback(notebook: Notebook, digest: dict[str, Any]) -> Notebook:
    return Notebook(
        facts=notebook.facts,
        plan=digest["plan_notes"] or notebook.plan,
        open_questions=list(dict.fromkeys(notebook.open_questions + digest["open_questions"])),
        assumptions=notebook.assumptions,
        decisions=notebook.decisions + digest["decisions"],
    )


def tokens(notebook: Notebook, chars_per_token: float) -> int:
    return int(len(notebook.model_dump_json()) / chars_per_token)


def trim(notebook: Notebook, max_tokens: int, chars_per_token: float) -> Notebook:
    """Drop the oldest entries until the notebook fits (decisions go first)."""
    nb = notebook.model_copy(deep=True)
    for field in ("decisions", "assumptions", "open_questions", "plan"):
        items: list[str] = getattr(nb, field)
        while items and tokens(nb, chars_per_token) > max_tokens:
            items.pop(0)
    return nb


def next_lessons(
    older: list[str], new: list[str], max_lessons: int, compressed: list[str] | None
) -> list[str]:
    """The lessons after a retro: the older ones (compressed by the summarizer, or else
    the newest of them) within what the new ones leave, then the new ones."""
    new = new[:max_lessons]
    room = max_lessons - len(new)
    if len(older) <= room:
        return [*older, *new]
    kept = compressed[:room] if compressed else (older[-room:] if room else [])
    return [*kept, *new]


def update_notebook(
    caller: AgentCaller,
    notebook: Notebook,
    work: RoundWork,
    report: RoundReport,
    new_lessons: list[str] | None = None,
) -> Notebook:
    config = caller.config
    limits = config.limits
    new_lessons = new_lessons or []
    room = max(limits.notebook_max_lessons - len(new_lessons), 0)
    compress = bool(new_lessons) and len(notebook.lessons) > room and room > 0
    notebook, closed = apply_closures(notebook, work)
    if closed:
        work.notes.append(f"notebook: the project manager closed {'; '.join(closed)}"[:1500])
    facts = next_facts(notebook, work, config.known_facts, limits.notebook_max_facts)
    added = [f for f in facts if f not in notebook.facts]
    if added:
        work.notes.append(f"notebook: known facts added: {'; '.join(added)}"[:1500])
    left_out = [
        f for f in (work.submission.add_facts if work.submission else []) if f.strip() not in facts
    ]
    if left_out:
        work.notes.append(f"notebook: known facts over the cap, left out: {'; '.join(left_out)}")
    digest = round_digest(caller.round, work, report)
    digest["closed"] = closed
    words = int(limits.notebook_max_tokens * 0.7)

    def check(nb: Notebook) -> list[str]:
        problems = []
        if len(nb.plan) > limits.notebook_max_plan:
            problems.append(
                f"{len(nb.plan)} plan items: keep at most {limits.notebook_max_plan}, the most "
                "important first (merge or drop the rest)"
            )
        if len(nb.open_questions) > limits.notebook_max_open_questions:
            problems.append(
                f"{len(nb.open_questions)} open questions: keep at most "
                f"{limits.notebook_max_open_questions}, the most important first"
            )
        return problems

    try:
        sub, _ = caller.call(
            agent=None,
            stage="notebook",
            task=NOTEBOOK_TASK.format(
                round=caller.round,
                notebook=notebook.model_dump_json(),
                digest=json.dumps(digest),
                words=words,
                max_plan=limits.notebook_max_plan,
                max_questions=limits.notebook_max_open_questions,
                lessons=(
                    LESSONS_TASK.format(
                        room=room, older="\n".join(f"- {x}" for x in notebook.lessons)
                    )
                    if compress
                    else ""
                ),
            ),
            submission=Notebook,
            tool_name="submit_notebook",
            tool_description="Submit the whole updated notebook.",
            effort=config.effort.summarizer,
            system=(NOTEBOOK_SYSTEM,),
            include_briefing=False,
            meta={
                "notebook": notebook.model_dump(),
                "new_decisions": digest["decisions"],
                "questions": digest["open_questions"],
                "notes": digest["plan_notes"],
                "compress_lessons": room if compress else None,
                "lessons": notebook.lessons,
            },
            validate=check,
        )
    except BudgetExceeded:
        sub = None
    # A parsed notebook can only be wrong on the caps, and capping fixes that below.
    updated = sub if sub is not None else _fallback(notebook, digest)
    updated = cap(updated, limits.notebook_max_plan, limits.notebook_max_open_questions)
    updated = trim(updated, limits.notebook_max_tokens, config.estimates.chars_per_token)
    updated.facts = facts  # kept by the code, never by the summarizer, and not trimmed
    updated.lessons = (
        next_lessons(
            notebook.lessons,
            new_lessons,
            limits.notebook_max_lessons,
            sub.lessons if compress and sub is not None else None,
        )
        if new_lessons
        else notebook.lessons
    )
    if new_lessons:
        work.notes.append(f"notebook: {len(new_lessons)} lesson(s) from the campaign retro added")
    return updated
