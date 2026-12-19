"""The team notebook: shared memory across rounds, updated and compressed each round."""

from __future__ import annotations

import json
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.schemas import Notebook
from ubs_agents.stages import RoundWork, dump_decision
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
decisions (newest last, one line each, with the round). Drop what is done or obsolete and
merge duplicates. Keep the whole notebook under {words} words. Call submit_notebook."""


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


def update_notebook(
    caller: AgentCaller, notebook: Notebook, work: RoundWork, report: RoundReport
) -> Notebook:
    config = caller.config
    digest = round_digest(caller.round, work, report)
    words = int(config.limits.notebook_max_tokens * 0.7)
    try:
        sub, errors = caller.call(
            agent=None,
            stage="notebook",
            task=NOTEBOOK_TASK.format(
                round=caller.round,
                notebook=notebook.model_dump_json(),
                digest=json.dumps(digest),
                words=words,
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
            },
        )
    except BudgetExceeded:
        sub, errors = None, ["budget"]
    updated = sub if sub is not None and not errors else _fallback(notebook, digest)
    return trim(updated, config.limits.notebook_max_tokens, config.estimates.chars_per_token)
