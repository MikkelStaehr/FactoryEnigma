"""The campaign retro: after the round in which a campaign's result is final, the project
manager looks back on the campaign: what went well, what the team would do differently
and what it learned about the plant, at most ``retro_max_points`` points in all.

A campaign's result is final in the round before the next campaign's raw seed arrives
(SPEC.md#raw-material-arrivals: what is not pelleted then is written off), and for the
last campaign in the game's last round: rounds 19, 31 and 38.

The project manager writes in English, like the rest of the team's work; the month log's
summarizer translates it in the same call as the rest of the log. "Learned" and "do
differently" go into the notebook's lessons for the next campaigns.
"""

from __future__ import annotations

import json
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.roles import Agent
from ubs_agents.schemas import Notebook, RetroSubmission
from ubs_sim.calendar import campaign_window
from ubs_sim.engine import RoundReport
from ubs_sim.engine.i45 import describe as describe_i45
from ubs_sim.rules import RULES, TOTAL_ROUNDS

RETRO_TASK = """# Your task: the retro of campaign {campaign} (after round {round})
Campaign {campaign}'s result is final this round. Below (JSON): every round from round
{since} to round {round} (the report's key figures) and the team's decisions in them
(applied and rejected, with the key assumption each rested on where it was given), the
disagreements and who won, and the team notebook.

{digest}

Look back on campaign {campaign} as the project manager, for the team and for the next
campaigns:
- `went_well`: what went well;
- `do_differently`: what the team would do differently, knowing what it knows now;
- `learned`: what the team learned about the plant (capacities, bottlenecks, lead times,
  losses, which assumptions held), with numbers where you have them.
One line each, concrete. At most {max_points} points in all, the most important first in
each list. `learned` and `do_differently` go into the notebook for the next campaigns.
Call submit_retro."""

RETRO_LISTS = ("went_well", "do_differently", "learned")


def retro_rounds() -> dict[int, int]:
    """Campaign -> the round after which its retro is written."""
    campaigns = int(RULES.campaigns.value)
    return {
        c: campaign_window(c + 1)[0] - 1 if c < campaigns else TOTAL_ROUNDS
        for c in range(1, campaigns + 1)
    }


def retro_campaign(round_: int) -> int | None:
    """The campaign whose retro is written after this round, if any."""
    return next((c for c, r in retro_rounds().items() if r == round_), None)


def retro_since(campaign: int) -> int:
    """The first round the retro looks at: the one after the previous retro."""
    return retro_rounds()[campaign - 1] + 1 if campaign > 1 else 1


def cap_points(sub: RetroSubmission, max_points: int) -> tuple[RetroSubmission, int]:
    """Keep at most ``max_points`` points, taking the lists' items in turn (so each list
    keeps its most important ones). Returns the capped retro and how many were dropped."""
    lists = {name: list(getattr(sub, name)) for name in RETRO_LISTS}
    kept: dict[str, list[str]] = {name: [] for name in RETRO_LISTS}
    total = sum(len(v) for v in lists.values())
    taken = 0
    depth = 0
    while taken < min(total, max_points):
        for name in RETRO_LISTS:
            if depth < len(lists[name]) and taken < max_points:
                kept[name].append(lists[name][depth])
                taken += 1
        depth += 1
    return RetroSubmission(**kept), total - taken


def report_digest(report: RoundReport) -> dict[str, Any]:
    """A round's key figures for the retro."""
    e = report.economics
    events: dict[str, int] = {}
    for ev in report.events:
        events[ev.kind] = events.get(ev.kind, 0) + 1
    return {
        "round": report.round,
        "pelleted_raw_t_campaign_measure": report.campaign_tons_raw,
        "raw_arrived_t": report.raw_arrived_t,
        "raw_waiting_t": report.raw_waiting_t,
        "raw_written_off_t": report.raw_written_off_t,
        "units_sold": e.units_sold,
        "cost_per_unit_eur": e.cost_per_unit_eur,
        "bottleneck": report.bottleneck.value if report.bottleneck else None,
        "blocking_hours": report.blocking_hours,
        "lots_in_germination_hold": report.lots_in_hold,
        "stopped_below_germination": {
            stage.value: {"lots": s.lots, "raw_t": s.raw_t}
            for stage, s in report.quality.stopped.items()
        },
        "capex_budget_left_eur": e.capex_budget_remaining_eur,
        "industry45": describe_i45(report.industry45),
        "events": events,
    }


def retro_digest(
    reports: list[RoundReport],
    rounds: dict[int, list[str]],
    disagreements: list[str],
    notebook: Notebook,
) -> str:
    """The retro's input: the reports, the decisions per round, the disagreements and the
    notebook (without its lessons, which the retro renews)."""
    return json.dumps(
        {
            "reports": [report_digest(r) for r in sorted(reports, key=lambda r: r.round)],
            "decisions": {f"round {r}": lines for r, lines in sorted(rounds.items())},
            "disagreements": disagreements,
            "notebook": notebook.model_dump(exclude={"lessons"}),
        },
        ensure_ascii=False,
    )


def write_retro(
    caller: AgentCaller,
    pm: Agent | None,
    campaign: int,
    round_: int,
    digest: str,
    notes: list[str],
) -> RetroSubmission | None:
    """The project manager's retro, capped; None (with a note) when it cannot be written."""
    if pm is None:
        notes.append(f"campaign {campaign} retro: no project manager employed")
        return None
    max_points = caller.config.limits.retro_max_points
    try:
        sub, _ = caller.call(
            agent=pm,
            stage="retro",
            task=RETRO_TASK.format(
                campaign=campaign,
                round=round_,
                since=retro_since(campaign),
                digest=digest,
                max_points=max_points,
            ),
            submission=RetroSubmission,
            tool_name="submit_retro",
            tool_description="Submit the campaign retro.",
            effort=caller.config.effort.retro,
            include_briefing=False,
            meta={"campaign": campaign},
        )
    except BudgetExceeded:  # after the simulation: skip it, as the log's translation
        notes.append(f"campaign {campaign} retro skipped: the budget is used up")
        return None
    if sub is None:
        notes.append(f"campaign {campaign} retro failed")
        return None
    sub, dropped = cap_points(sub, max_points)
    if dropped:
        notes.append(f"campaign {campaign} retro: {dropped} point(s) over {max_points} left out")
    return sub


def retro_lessons(campaign: int, sub: RetroSubmission) -> list[str]:
    """The notebook lessons a retro adds: what was learned, then what to do differently."""
    return [f"C{campaign} learned: {x}" for x in sub.learned] + [
        f"C{campaign} do differently: {x}" for x in sub.do_differently
    ]
