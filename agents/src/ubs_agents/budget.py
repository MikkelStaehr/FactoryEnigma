"""Hard USD limits per run and per round, checked before every model call."""

from __future__ import annotations

from typing import Literal


class BudgetExceeded(Exception):
    def __init__(self, scope: Literal["run", "round"], needed: float, left: float) -> None:
        super().__init__(
            f"{scope} budget: a call may cost up to ${needed:.3f}, only ${left:.3f} left"
        )
        self.scope = scope


class BudgetGuard:
    """Tracks spend; ``check`` refuses a call whose worst case does not fit.

    ``reserve`` keeps money free in the round, so optional stages (research,
    discussion) cannot use up what the decision, review and log need.
    """

    def __init__(self, max_run_usd: float, max_round_usd: float, spent_run: float = 0.0) -> None:
        self.max_run = max_run_usd
        self.max_round = max_round_usd
        self.spent_run = spent_run
        self.spent_round = 0.0

    def start_round(self) -> None:
        self.spent_round = 0.0

    def run_left(self) -> float:
        return self.max_run - self.spent_run

    def round_left(self) -> float:
        return min(self.max_round - self.spent_round, self.run_left())

    def check(self, worst_case: float, reserve: float = 0.0) -> None:
        if worst_case > self.run_left():
            raise BudgetExceeded("run", worst_case, self.run_left())
        if worst_case + reserve > self.max_round - self.spent_round:
            raise BudgetExceeded("round", worst_case + reserve, self.max_round - self.spent_round)

    def charge(self, usd: float) -> None:
        self.spent_run += usd
        self.spent_round += usd
