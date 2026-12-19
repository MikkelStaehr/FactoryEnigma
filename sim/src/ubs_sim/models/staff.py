"""Staff members and their cost."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ubs_sim.enums import CostCenter, StaffRole, WageClass
from ubs_sim.models.common import Id, Round, SimModel
from ubs_sim.rules import ROLE_COST_CENTER, ROLE_WAGE_CLASS, RULES, hourly_rate_dkk, monthly_hours


class StaffMember(SimModel):
    """A person on the team or on the floor.

    ``hourly_rate_dkk`` must equal the locked rate for the wage class
    (SPEC.md#staff-and-wages). Consultants are paid only for ``hours_per_month``;
    everyone else is paid 1,924 h/year.
    """

    id: Id
    name: str | None = None
    role: StaffRole
    wage_class: WageClass
    hourly_rate_dkk: float
    hired_round: Round
    left_round: Round | None = None
    hours_per_month: float | None = Field(default=None, gt=0)
    specialty: str | None = None  # what a consultant is hired for (agents use it)

    @model_validator(mode="after")
    def _check_terms(self) -> Self:
        expected_class = ROLE_WAGE_CLASS[self.role]
        if self.wage_class is not expected_class:
            raise ValueError(
                f"staff {self.id!r}: role {self.role.value} has wage class "
                f"{expected_class.value}, not {self.wage_class.value}"
            )
        expected_rate = hourly_rate_dkk(self.wage_class)
        if self.hourly_rate_dkk != expected_rate:
            raise ValueError(
                f"staff {self.id!r}: hourly rate for {self.wage_class.value} is "
                f"{expected_rate:g} DKK, not {self.hourly_rate_dkk:g}"
            )
        is_consultant = self.wage_class is WageClass.CONSULTANT
        if is_consultant and self.hours_per_month is None:
            raise ValueError(f"consultant {self.id!r} needs hours_per_month (paid hours only)")
        if not is_consultant and self.hours_per_month is not None:
            raise ValueError(f"staff {self.id!r}: hours_per_month is only for consultants")
        if self.left_round is not None and self.left_round <= self.hired_round:
            raise ValueError(f"staff {self.id!r}: left_round must be after hired_round")
        return self

    @property
    def cost_center(self) -> CostCenter:
        return ROLE_COST_CENTER[self.role]

    def employed_in(self, round_: int) -> bool:
        return self.hired_round <= round_ and (self.left_round is None or round_ < self.left_round)

    def monthly_cost_eur(self, round_: int) -> float:
        """Wage cost in a round, in EUR (0 when not employed)."""
        if not self.employed_in(round_):
            return 0.0
        hours = self.hours_per_month if self.hours_per_month is not None else monthly_hours()
        return self.hourly_rate_dkk * hours / RULES.dkk_per_eur.value
