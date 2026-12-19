"""Ledger: the capex budget (EUR 30 million) and operating costs.

* ``capex_budget`` - machines, construction, utilities, project roles and
  consultants. Paid from the budget, which may never be exceeded.
* ``opex`` - operations staff (maintenance manager, shift supervisors, operators),
  energy, maintenance, raw material. Not paid from the budget; part of cost per unit.
* Depreciation is non-cash: computed from capex entries with a useful life and
  part of cost per unit. See SPEC.md#greenfield-and-budget.

Amounts are postings (simulation state) and are not provenance-tagged.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ubs_sim.enums import CapexCategory, OpexCategory
from ubs_sim.figure import PositiveFigure
from ubs_sim.models.common import Id, Round, SimModel

_EUR_TOLERANCE = 1e-6


class CapexEntry(SimModel):
    round: Round
    category: CapexCategory
    amount_eur: float = Field(gt=0)
    description: str
    ref_id: Id | None = None  # machine, utility unit, building or staff id
    useful_life_years: PositiveFigure | None = None  # None: not depreciated
    in_service_round: Round | None = None  # depreciation starts here

    @model_validator(mode="after")
    def _check_depreciation(self) -> Self:
        if self.in_service_round is not None and self.useful_life_years is None:
            raise ValueError("in_service_round requires useful_life_years")
        return self

    def depreciation_eur(self, round_: int) -> float:
        """Straight-line depreciation charged in a round."""
        if self.useful_life_years is None or self.in_service_round is None:
            return 0.0
        months = self.useful_life_years.value * 12
        if self.in_service_round <= round_ < self.in_service_round + months:
            return self.amount_eur / months
        return 0.0


class OpexEntry(SimModel):
    round: Round
    category: OpexCategory
    amount_eur: float = Field(gt=0)
    description: str
    ref_id: Id | None = None


class CapexBudget(SimModel):
    budget_eur: PositiveFigure
    entries: list[CapexEntry] = []

    @model_validator(mode="after")
    def _within_budget(self) -> Self:
        if self.spent_eur > self.budget_eur.value + _EUR_TOLERANCE:
            raise ValueError(
                f"capex budget exceeded: spent {self.spent_eur:,.0f} EUR of "
                f"{self.budget_eur.value:,.0f} EUR"
            )
        return self

    @property
    def spent_eur(self) -> float:
        return sum(e.amount_eur for e in self.entries)

    @property
    def remaining_eur(self) -> float:
        return self.budget_eur.value - self.spent_eur


class Ledger(SimModel):
    capex_budget: CapexBudget
    opex: list[OpexEntry] = []

    def capex_eur(self, round_: int | None = None) -> float:
        return sum(
            e.amount_eur for e in self.capex_budget.entries if round_ is None or e.round == round_
        )

    def opex_eur(self, round_: int | None = None) -> float:
        return sum(e.amount_eur for e in self.opex if round_ is None or e.round == round_)

    def depreciation_eur(self, round_: int) -> float:
        return sum(e.depreciation_eur(round_) for e in self.capex_budget.entries)
