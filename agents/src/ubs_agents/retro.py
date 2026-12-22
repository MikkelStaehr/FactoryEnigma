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
import re
from collections import Counter, defaultdict
from typing import Any

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.roles import Agent
from ubs_agents.schemas import Notebook, RetroSubmission
from ubs_sim import FactoryState
from ubs_sim.calendar import campaign_window
from ubs_sim.engine import RoundReport, campaign_results
from ubs_sim.engine.flow import DONE
from ubs_sim.engine.i45 import describe as describe_i45
from ubs_sim.engine.runner import finished_pelleting
from ubs_sim.enums import OpexCategory
from ubs_sim.rules import RULES, TOTAL_ROUNDS

RETRO_TASK = """# Your task: the retro of campaign {campaign} (after round {round})
Campaign {campaign}'s result is final this round. Below (JSON): the campaign overview the
simulator computed for rounds {since} to {round} (`overview`: totals, then each round),
the team's decisions in those rounds (applied and rejected, with the key assumption each
rested on where it was given), the disagreements and who won, and the team notebook.

{digest}

Look back on campaign {campaign} as the project manager, for the team and for the next
campaigns:
- `went_well`: what went well;
- `do_differently`: what the team would do differently, knowing what it knows now;
- `learned`: what the team learned about the plant (capacities, bottlenecks, lead times,
  losses, which assumptions held).
Numbers: take every number from `overview` and quote it exactly as it stands there, with
its unit (for example `raw_not_pelleted_t`: 800 -> "800 t not pelleted"). Do not estimate,
round, add up, subtract or work out any other number; a number that is not in the
overview stays out, said in words instead. Round numbers (r20), campaign numbers and
counts of machines or lines are fine. The code checks every number against the overview
and marks one that is more than 10 % off as deviating from the simulator.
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


_OVERRUN = re.compile(r"final price EUR ([\d,]+), \d+% over the estimate of EUR ([\d,]+)")


def _t(value: float) -> float:
    return float(round(value))


def campaign_overview(
    campaign: int, reports: list[RoundReport], state: FactoryState | None = None
) -> dict[str, Any]:
    """The campaign's figures as the simulator computed them, for the retro to quote:
    totals over the rounds since the last retro, then each round, and the earlier
    campaigns' results. ``reports`` may start at round 1; ``state`` is the state after
    the retro round (for the seed not pelleted yet)."""
    since = retro_since(campaign)
    everything = sorted(reports, key=lambda r: r.round)
    reps = [r for r in everything if r.round >= since]
    first, last = campaign_window(campaign)
    window = [r for r in reps if first <= r.round <= last]
    lost: dict[str, float] = defaultdict(float)
    earlier_lost: dict[str, float] = defaultdict(float)
    for rep in reps:
        for w in rep.write_offs:
            if w.campaign == campaign:
                lost[w.kind] += w.raw_t
            elif w.campaign is not None:
                earlier_lost[f"campaign {w.campaign}"] += w.raw_t
    overruns = [
        float(m.group(1).replace(",", "")) - float(m.group(2).replace(",", ""))
        for rep in reps
        for e in rep.events
        if e.kind == "price_overrun" and (m := _OVERRUN.search(e.detail))
    ]
    events = Counter(e.kind for rep in reps for e in rep.events)
    down: dict[str, float] = defaultdict(float)
    blocked: dict[str, float] = defaultdict(float)
    for rep in reps:
        for step in rep.steps:
            down[step.stage.value] += step.down_hours
            blocked[step.stage.value] += step.blocked_hours
    stopped_lots = sum(s.lots for rep in reps for s in rep.quality.stopped.values())
    stopped_t = sum(s.raw_t for rep in reps for s in rep.quality.stopped.values())
    yields = [r.quality.yield_to_pelleting for r in window if r.quality.yield_to_pelleting]
    units = sum(r.economics.units_sold for r in reps)
    cost = sum(r.economics.opex_eur + r.economics.depreciation_eur for r in reps)
    end = reps[-1]
    not_pelleted = 0.0
    if state is not None:
        not_pelleted = sum(  # raw t, as the write-off will count them
            lot.raw_t
            for lot in state.lots
            if lot.campaign == campaign and lot.status not in DONE and not finished_pelleting(lot)
        )
    totals: dict[str, Any] = {
        "rounds": f"{reps[0].round}-{end.round}",
        "campaign_window": f"rounds {first}-{last}",
        "pelleted_raw_t": _t(sum(r.campaign_tons_raw for r in window)),
        "raw_arrived_t": _t(sum(r.raw_arrived_t for r in window)),
        "raw_lost_t_by_kind": {k: _t(v) for k, v in sorted(lost.items())},
        "raw_not_pelleted_t": _t(not_pelleted),
        "earlier_campaigns_written_off_t": {k: _t(v) for k, v in sorted(earlier_lost.items())},
        "stopped_below_germination": {"lots": stopped_lots, "raw_t": _t(stopped_t)},
        "yield_to_pelleting_pct": (
            sorted({round(y * 100, 1) for y in (min(yields), max(yields))}) if yields else None
        ),
        "tons_sold_t": _t(sum(r.economics.tons_sold for r in reps)),
        "units_sold": _t(units),
        "cost_per_unit_eur": round(cost / units, 2) if units > 0 else None,
        "opex_eur": _t(sum(r.economics.opex_eur for r in reps)),
        "raw_material_eur": _t(
            sum(r.economics.opex_by_category.get(OpexCategory.RAW_MATERIAL, 0.0) for r in reps)
        ),
        "depreciation_eur": _t(sum(r.economics.depreciation_eur for r in reps)),
        "capex_budget_eur": _t(state.ledger.capex_budget.budget_eur.value) if state else None,
        "capex_budget_left_eur": _t(end.economics.capex_budget_remaining_eur),
        "committed_capex_eur": _t(end.economics.committed_capex_eur),
        "price_overruns": {
            "count": events["price_overrun"],
            "over_estimate_eur": _t(sum(overruns)),
        },
        "delivery_delays": events["delivery_delay"],
        "breakdowns": events["breakdown"],
        "downtime_h_by_step": {k: _t(v) for k, v in down.items() if v > 0},
        "blocked_h_by_step": {k: _t(v) for k, v in blocked.items() if v > 0},
        "bottleneck_rounds": dict(Counter(r.bottleneck.value for r in window if r.bottleneck)),
        "no_buffer": [
            f"r{r.round} {e.subject}" for r in reps for e in r.events if e.kind == "no_buffer"
        ],
        "waiting_for_utilities": sorted(
            {e.subject for r in reps for e in r.events if e.kind == "waiting_for_utilities"}
        ),
        "industry45": describe_i45(end.industry45),
    }
    rounds = [
        {
            "round": r.round,
            "raw_arrived_t": _t(r.raw_arrived_t),
            "pelleted_raw_t": _t(r.campaign_tons_raw),
            "raw_lost_t": _t(r.raw_written_off_t),
            "tons_sold_t": _t(r.economics.tons_sold),
            "units_sold": _t(r.economics.units_sold),
            "bottleneck": r.bottleneck.value if r.bottleneck else None,
            "bottleneck_utilisation_pct": (
                round(r.step(r.bottleneck).utilization * 100, 1) if r.bottleneck else None
            ),
            "cost_per_unit_eur": (
                round(r.economics.cost_per_unit_eur, 2)
                if r.economics.cost_per_unit_eur is not None
                else None
            ),
            "blocked_h": _t(r.blocking_hours),
            "downtime_h": _t(sum(s.down_hours for s in r.steps)),
            "events": dict(Counter(e.kind for e in r.events)),
        }
        for r in reps
    ]
    earlier = {
        f"campaign {c.campaign}": {
            "pelleted_raw_t": _t(c.tons_raw),
            "raw_lost_t": _t(c.raw_written_off_t),
            "units_sold": _t(c.units_sold),
            "cost_per_unit_eur": (
                round(c.cost_per_unit_eur, 2) if c.cost_per_unit_eur is not None else None
            ),
        }
        for c in campaign_results(everything)
        if c.campaign < campaign
    }
    return {"campaign": campaign, "totals": totals, "rounds": rounds, "earlier_campaigns": earlier}


def retro_digest(
    overview: dict[str, Any],
    rounds: dict[int, list[str]],
    disagreements: list[str],
    notebook: Notebook,
) -> str:
    """The retro's input: the campaign overview, the decisions per round, the
    disagreements and the notebook (without its lessons, which the retro renews)."""
    return json.dumps(
        {
            "overview": overview,
            "decisions": {f"round {r}": lines for r, lines in sorted(rounds.items())},
            "disagreements": disagreements,
            "notebook": notebook.model_dump(exclude={"lessons"}),
        },
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------- the number check

_UNITS = (  # what follows a number -> its unit; None: a unit the overview does not hold
    (
        re.compile(
            r"^\s*(t/h|kw\b|kwh|m3|m²|m2|°c|months?\b|days?\b|weeks?\b|years?\b|"
            r"lines?\b|lots?\b|machines?\b|rounds?\b|points?\b|x\b)",
            re.I,
        ),
        None,
    ),
    (re.compile(r"^\s*(t|tons?|tonnes?)\b", re.I), "t"),
    (re.compile(r"^\s*(eur|euros?|€)", re.I), "eur"),
    (re.compile(r"^\s*(%|percent|pct)", re.I), "pct"),
    (re.compile(r"^\s*(h|hours?|hrs)\b", re.I), "h"),
    (re.compile(r"^\s*units?\b", re.I), "units"),
)
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([MmKk])?(?![\w])")
_SKIP_BEFORE = re.compile(
    r"([A-Za-z]-|\b[RrCcQ]-?|\b(?:rounds?|campaigns?|years?|round|r|q)\s+)$", re.I
)
_MULTIPLIER = re.compile(r"^\s*(million|mio\.?|m\b)", re.I)


def _unit_of(key: str) -> str | None:
    if key.endswith("_t") or key == "raw_t":
        return "t"
    if key.endswith("_eur"):
        return "eur"
    if key.endswith("_h") or key.startswith(("downtime_h", "blocked_h")):
        return "h"
    if key.endswith("_pct"):
        return "pct"
    if "units" in key:
        return "units"
    return None


def overview_numbers(
    overview: Any, unit: str | None = None, path: str = ""
) -> list[tuple[float, str | None, str]]:
    """Every number in the overview with the unit its key gives (inherited by nested
    dicts and lists) and the path of keys to it."""
    out: list[tuple[float, str | None, str]] = []
    if isinstance(overview, dict):
        for key, value in overview.items():
            out += overview_numbers(value, _unit_of(str(key)) or unit, f"{path}/{key}")
    elif isinstance(overview, list):
        for value in overview:
            out += overview_numbers(value, unit, path)
    elif isinstance(overview, (int, float)) and not isinstance(overview, bool):
        out.append((float(overview), unit, path))
    return out


# Words near a number -> the overview keys it can only come from
_TOPICS = (
    (
        r"written.off|write.?off|lost|loss|not pelleted|backlog|left over|leftover",
        ("raw_lost", "not_pelleted", "written_off"),
    ),
    (r"pellet", ("pelleted_raw_t",)),
    (r"arriv|intake|came in", ("raw_arrived",)),
    (r"\bsold\b|\bsales?\b", ("sold",)),
    (r"overrun", ("price_overruns",)),
    (r"block", ("blocked_h",)),
    (r"downtime|breakdown|repair", ("downtime_h", "breakdowns")),
    (r"per unit|unit cost", ("cost_per_unit",)),
    (r"budget|committed|capex", ("capex", "committed")),
    (r"stopped|germination", ("stopped_below_germination",)),
    (r"utili[sz]", ("utilisation",)),
)


def _clause(text: str, start: int, end: int) -> str:
    """The sentence part around a number: from the last ';', ':' or sentence end before
    it to the next after it."""
    stops = [m.end() for m in re.finditer(r"[;:]|[.!?](?=\s|$)", text[:start])]
    after = re.search(r"[;:]|[.!?](?=\s|$)", text[end:])
    return text[(stops[-1] if stops else 0) : end + (after.start() if after else len(text))]


def _topic_keys(context: str) -> set[str]:
    return {key for words, keys in _TOPICS if re.search(words, context, re.I) for key in keys}


def text_numbers(text: str) -> list[tuple[float, str | None, str, str]]:
    """The numbers a retro point states: (value, unit, as written). Round and campaign
    references, ids (M-PEL-1) and small counts without a unit are left out."""
    found = []
    for m in _NUMBER.finditer(text):
        before, after = text[max(0, m.start() - 12) : m.start()], text[m.end() : m.end() + 14]
        if _SKIP_BEFORE.search(before):
            continue
        value = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        written = m.group(0)
        if m.group(3):  # 16.5M, 450k
            value *= 1e6 if m.group(3) in "Mm" else 1e3
        mult = None if m.group(3) else _MULTIPLIER.match(after)
        if mult:
            value *= 1e6
            after = after[mult.end() :]
            written += mult.group(0)
        unit = "eur" if re.search(r"(eur|€)\s*$", before, re.I) else None
        known = True
        for pattern, name in _UNITS:
            hit = pattern.match(after)
            if hit:
                if name is None or re.match(r"\s*(per\b|/)", after[hit.end() :], re.I):
                    known = False  # a unit the overview lacks, or a rate (t per t)
                else:
                    unit = name
                    written += hit.group(0)
                break
        if not known or (unit is None and value < 10):
            continue
        context = _clause(text, m.start(), m.end())
        found.append((value, unit, written.strip(), context))
    return found


def check_numbers(
    sub: RetroSubmission, overview: dict[str, Any], tolerance: float = 0.10
) -> dict[str, list[list[str]]]:
    """Per list and point: the numbers more than ``tolerance`` from every overview number
    they can come from, as "<as written> (overview: <nearest>)". A number next to words
    such as "written off" or "pelleted" is compared with those figures only; otherwise
    with every figure of its unit (or every figure, without a unit)."""
    numbers = overview_numbers(overview)
    flags: dict[str, list[list[str]]] = {}
    for name in RETRO_LISTS:
        per_point = []
        for point in getattr(sub, name):
            bad = []
            for value, unit, written, context in text_numbers(point):
                keys = _topic_keys(context)
                topical = [(v, u) for v, u, path in numbers if any(k in path for k in keys)]
                if unit:
                    topical = [(v, u) for v, u in topical if u == unit]
                pool = topical or [(v, u) for v, u, _ in numbers if unit is None or u == unit]
                if not pool:
                    continue
                nearest, nearest_unit = min(pool, key=lambda vu: abs(vu[0] - value))
                off = abs(value - nearest) / abs(nearest) if nearest else abs(value)
                if off > tolerance:
                    shown = f"{nearest:,.2f}".rstrip("0").rstrip(".")
                    suffix = f" {nearest_unit}" if nearest_unit else ""
                    bad.append(f"{written} (overview: {shown}{suffix})")
            per_point.append(bad)
        flags[name] = per_point
    return flags


def flagged_count(flags: dict[str, list[list[str]]]) -> int:
    return sum(len(bad) for points in flags.values() for bad in points)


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


def retro_lessons(
    campaign: int, sub: RetroSubmission, flags: dict[str, list[list[str]]] | None = None
) -> list[str]:
    """The notebook lessons a retro adds: what was learned, then what to do differently.
    A point with a number that deviates from the simulator says so."""

    def lesson(name: str, label: str, i: int, text: str) -> str:
        bad = (flags or {}).get(name, [])
        bad = bad[i] if i < len(bad) else []
        note = f" [number check: {'; '.join(bad)} deviates from the simulator]" if bad else ""
        return f"C{campaign} {label}: {text}{note}"

    return [lesson("learned", "learned", i, x) for i, x in enumerate(sub.learned)] + [
        lesson("do_differently", "do differently", i, x) for i, x in enumerate(sub.do_differently)
    ]
