"""Working time per process step: shift patterns and crews (SPEC.md#shifts).

Times inside a round are hours from the first day of the month at 00:00.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache

from ubs_sim.calendar import campaign_of, campaign_window, round_start_date
from ubs_sim.enums import YEAR_ROUND_STAGES, FlowStage
from ubs_sim.models import LegacyLine, ShiftPattern, SimParams
from ubs_sim.rules import RULES, TOTAL_ROUNDS

EPS = 1e-9
Interval = tuple[float, float]


def round_bounds(start_date: date, round_: int) -> tuple[datetime, float]:
    """Start of a round as a datetime, and its length in hours."""
    first = round_start_date(start_date, round_)
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    t0 = datetime(first.year, first.month, 1)
    return t0, (nxt - first).days * 24.0


def campaign_end(start_date: date, campaign: int) -> datetime:
    """Midnight after the last day of a campaign."""
    _, last = campaign_window(campaign)
    t0, hours = round_bounds(start_date, last)
    return t0 + timedelta(hours=hours)


def campaign_month_index(round_: int) -> int | None:
    """1 for the first month of a campaign, 2 for the second, ...; None outside."""
    campaign = campaign_of(round_)
    if campaign is None:
        return None
    return round_ - campaign_window(campaign)[0] + 1


def crews(stage: FlowStage, round_: int, params: SimParams) -> int:
    """Shift crews a step employs in a round (0 when it does not run)."""
    index = campaign_month_index(round_)
    if index is not None:
        if index <= RULES.baseline_initial_shift_months.value:
            return int(RULES.baseline_shift_crews_initial.value)
        return int(RULES.baseline_shift_crews_later.value)
    if stage in YEAR_ROUND_STAGES:
        return int(params.off_campaign_crews.value)
    return 0


def shift_pattern(stage: FlowStage, round_: int, params: SimParams) -> ShiftPattern | None:
    n_crews = crews(stage, round_, params)
    if n_crews == 0:
        return None
    if campaign_month_index(round_) is None:
        return params.off_campaign_shift
    if n_crews == int(RULES.baseline_shift_crews_initial.value):
        return params.shift_4_crews
    return params.shift_3_crews


class Schedule:
    """Sorted, non-overlapping working intervals within a round."""

    def __init__(self, intervals: list[Interval]) -> None:
        merged: list[Interval] = []
        for a, b in sorted(intervals):
            if b - a <= EPS:
                continue
            if merged and a <= merged[-1][1] + EPS:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        self.intervals = merged

    @property
    def total(self) -> float:
        return sum(b - a for a, b in self.intervals)

    def next_start(self, t: float) -> float | None:
        """``t`` if working at ``t``, else the start of the next interval (None if none)."""
        for a, b in self.intervals:
            if t < b - EPS:
                return max(a, t)
        return None

    def interval_end(self, t: float) -> float:
        for a, b in self.intervals:
            if a - EPS <= t < b - EPS:
                return b
        return t

    def overlap(self, start: float, end: float) -> float:
        """Working hours within ``[start, end)``."""
        return sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.intervals)

    def without(self, start: float, end: float) -> Schedule:
        """This schedule with ``[start, end)`` removed."""
        out: list[Interval] = []
        for a, b in self.intervals:
            if b <= start or a >= end:
                out.append((a, b))
                continue
            if a < start:
                out.append((a, start))
            if b > end:
                out.append((end, b))
        return Schedule(out)


def working_schedule(
    stage: FlowStage, round_: int, start_date: date, params: SimParams
) -> Schedule:
    """Scheduled working time of a step in a round, from its shift pattern."""
    pattern = shift_pattern(stage, round_, params)
    if pattern is None:
        return Schedule([])
    t0, hours = round_bounds(start_date, round_)
    hours_per_day = pattern.hours_per_day.value
    days_per_week = int(pattern.days_per_week.value)
    offset = 0.0 if hours_per_day >= 24 else params.shift_start_hour.value
    intervals: list[Interval] = []
    for day in range(int(hours // 24)):
        if (t0 + timedelta(days=day)).weekday() >= days_per_week:
            continue
        start = day * 24 + offset
        intervals.append((start, min(start + hours_per_day, hours)))
    return Schedule(intervals)


@lru_cache(maxsize=256)
def _baseline_hours(stage: FlowStage, start_date: date, params_json: str) -> float:
    params = SimParams.model_validate_json(params_json)
    first, last = campaign_window(1)
    if stage in YEAR_ROUND_STAGES:
        last = min(first + 11, TOTAL_ROUNDS)
    return sum(working_schedule(stage, r, start_date, params).total for r in range(first, last + 1))


def legacy_rate_raw_t_per_h(
    stage: FlowStage, legacy: LegacyLine, start_date: date, params: SimParams
) -> float:
    """Net black-box rate of a legacy line in raw-seed tons per working hour.

    The legacy capacity is spread over the working hours of a full campaign (campaign
    steps) or of a full campaign year (year-round steps), using campaign 1's calendar.
    """
    hours = _baseline_hours(stage, start_date, params.model_dump_json())
    return legacy.capacity_t_per_campaign.value / hours if hours > 0 else 0.0
