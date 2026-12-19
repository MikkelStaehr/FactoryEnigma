"""Round calendar: 1 round = 1 month, round 1 = January of year 1 (SPEC.md#time)."""

from __future__ import annotations

import math
from datetime import date

from ubs_sim.rules import RULES, TOTAL_ROUNDS


def _check_round(round_: int) -> None:
    if not 1 <= round_ <= TOTAL_ROUNDS:
        raise ValueError(f"round must be in 1..{TOTAL_ROUNDS}, got {round_}")


def year_month(round_: int) -> tuple[int, int]:
    """Return ``(year, month)`` for a round, with year 1 being the first game year."""
    _check_round(round_)
    return (round_ - 1) // 12 + 1, (round_ - 1) % 12 + 1


def round_start_date(start_date: date, round_: int) -> date:
    """Calendar date of the first day of a round, given the game's start date."""
    year, month = year_month(round_)
    return date(start_date.year + year - 1, month, 1)


def campaign_window(campaign: int) -> tuple[int, int]:
    """First and last round (inclusive) of a campaign, 1-based."""
    n_campaigns = int(RULES.campaigns.value)
    if not 1 <= campaign <= n_campaigns:
        raise ValueError(f"campaign must be in 1..{n_campaigns}, got {campaign}")
    start_month = int(RULES.campaign_start_month.value)
    end_month = int(RULES.campaign_end_month.value)
    length = (end_month - start_month) % 12 + 1
    first = (campaign - 1) * 12 + start_month
    return first, first + length - 1


def campaign_of(round_: int) -> int | None:
    """The campaign a round belongs to, or None outside the campaign windows."""
    _check_round(round_)
    for campaign in range(1, int(RULES.campaigns.value) + 1):
        first, last = campaign_window(campaign)
        if first <= round_ <= last:
            return campaign
    return None


def months_to_rounds(months: float) -> int:
    """Whole rounds needed to cover a duration in months (rounded up)."""
    if months < 0:
        raise ValueError("months must be >= 0")
    return math.ceil(round(months, 6))  # round() strips float noise before ceil


def delivery_round(ordered_round: int, lead_time_months: float) -> int:
    """Round in which ordered equipment arrives on site."""
    return ordered_round + months_to_rounds(lead_time_months)


def ready_round(install_start_round: int, commissioning_months: float) -> int:
    """First round in which equipment can produce.

    Commissioning (setup and stress test) counts from the round installation
    starts (SPEC.md#machines).
    """
    return install_start_round + months_to_rounds(commissioning_months)
