"""Locked game rules from SPEC.md.

These values are fixed by the game design and cannot be changed by a scenario.
Every number is a :class:`Figure` whose source points at the SPEC.md section
that defines it.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from ubs_sim.enums import CostCenter, StaffRole, WageClass
from ubs_sim.figure import Figure


def _spec(value: float, anchor: str) -> Figure:
    return Figure(value=value, source=f"SPEC.md#{anchor}")


class GameRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Time (SPEC.md#time, #campaign)
    total_rounds: Figure
    campaigns: Figure
    campaign_start_month: Figure
    campaign_end_month: Figure

    # Today's plant and the target (SPEC.md#campaign)
    baseline_tons_per_campaign: Figure
    target_tons_per_campaign: Figure
    baseline_shift_crews_initial: Figure
    baseline_initial_shift_months: Figure
    baseline_shift_crews_later: Figure

    # Factory layout and raw material (SPEC.md#lines-and-coupling, #process-flow)
    max_lines_per_step: Figure
    raw_batch_min_t: Figure
    raw_batch_max_t: Figure

    # Machines and legacy equipment (SPEC.md#machines, #legacy-equipment)
    commissioning_months: Figure
    legacy_removal_deadline_round: Figure  # all legacy gone by this round (July, year 2)

    # Staff (SPEC.md#staff-and-wages)
    hours_per_year: Figure
    dkk_per_eur: Figure
    hourly_rate_dkk: dict[WageClass, Figure]

    # Raw material (SPEC.md#raw-material-value)
    raw_material_dkk_per_t: Figure


RULES = GameRules(
    total_rounds=_spec(38, "time"),
    campaigns=_spec(3, "time"),
    campaign_start_month=_spec(8, "campaign"),
    campaign_end_month=_spec(2, "campaign"),
    baseline_tons_per_campaign=_spec(3300, "campaign"),
    target_tons_per_campaign=_spec(6600, "campaign"),
    baseline_shift_crews_initial=_spec(4, "campaign"),
    baseline_initial_shift_months=_spec(3, "campaign"),
    baseline_shift_crews_later=_spec(3, "campaign"),
    max_lines_per_step=_spec(2, "lines-and-coupling"),
    raw_batch_min_t=_spec(1, "process-flow"),
    raw_batch_max_t=_spec(35, "process-flow"),
    commissioning_months=_spec(2, "machines"),
    legacy_removal_deadline_round=_spec(19, "legacy-equipment"),
    hours_per_year=_spec(1924, "staff-and-wages"),
    dkk_per_eur=_spec(7.46, "staff-and-wages"),
    hourly_rate_dkk={
        WageClass.BLUE_COLLAR: _spec(240, "staff-and-wages"),
        WageClass.WHITE_COLLAR: _spec(350, "staff-and-wages"),
        WageClass.MANAGEMENT: _spec(500, "staff-and-wages"),
        WageClass.CONSULTANT: _spec(2000, "staff-and-wages"),
    },
    raw_material_dkk_per_t=_spec(1_000_000, "raw-material-value"),
)

TOTAL_ROUNDS: int = int(RULES.total_rounds.value)
MAX_LINES_PER_STEP: int = int(RULES.max_lines_per_step.value)
LEGACY_REMOVAL_DEADLINE: int = int(RULES.legacy_removal_deadline_round.value)

ROLE_WAGE_CLASS: dict[StaffRole, WageClass] = {
    StaffRole.PROJECT_MANAGER: WageClass.MANAGEMENT,
    StaffRole.PROCESS_ENGINEER: WageClass.WHITE_COLLAR,
    StaffRole.AUTOMATION_OT_ENGINEER: WageClass.WHITE_COLLAR,
    StaffRole.CONTROLLER: WageClass.WHITE_COLLAR,
    StaffRole.DATA_ML_DEVELOPER: WageClass.WHITE_COLLAR,
    StaffRole.MAINTENANCE_MANAGER: WageClass.MANAGEMENT,
    StaffRole.RISK_MANAGER: WageClass.MANAGEMENT,
    StaffRole.SHIFT_SUPERVISOR: WageClass.BLUE_COLLAR,
    StaffRole.CONSULTANT: WageClass.CONSULTANT,
    StaffRole.OPERATOR: WageClass.BLUE_COLLAR,
}

# Project roles and consultants are paid from the capex budget. Operations roles are
# opex and count in cost per unit. See SPEC.md#staff-and-wages.
OPERATIONS_ROLES: frozenset[StaffRole] = frozenset(
    {StaffRole.MAINTENANCE_MANAGER, StaffRole.SHIFT_SUPERVISOR, StaffRole.OPERATOR}
)
ROLE_COST_CENTER: dict[StaffRole, CostCenter] = {
    role: CostCenter.OPERATIONS if role in OPERATIONS_ROLES else CostCenter.PROJECT
    for role in StaffRole
}

CORE_TEAM: tuple[StaffRole, ...] = (
    StaffRole.PROJECT_MANAGER,
    StaffRole.PROCESS_ENGINEER,
    StaffRole.AUTOMATION_OT_ENGINEER,
    StaffRole.CONTROLLER,
)

HIREABLE_LATER: tuple[StaffRole, ...] = (
    StaffRole.DATA_ML_DEVELOPER,
    StaffRole.MAINTENANCE_MANAGER,
    StaffRole.RISK_MANAGER,
    StaffRole.SHIFT_SUPERVISOR,
)


def hourly_rate_dkk(wage_class: WageClass) -> float:
    return RULES.hourly_rate_dkk[wage_class].value


def hourly_rate_eur(wage_class: WageClass) -> float:
    return hourly_rate_dkk(wage_class) / RULES.dkk_per_eur.value


def raw_material_eur_per_t() -> float:
    """Value of one ton of raw seed in EUR (1,000,000 DKK at the locked exchange rate)."""
    return RULES.raw_material_dkk_per_t.value / RULES.dkk_per_eur.value


def monthly_hours() -> float:
    """Paid hours per month for a salaried employee (1,924 h/year / 12)."""
    return RULES.hours_per_year.value / 12
