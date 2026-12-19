"""Round calendar, machine readiness, wages and depreciation."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.calendar import (
    campaign_of,
    campaign_window,
    delivery_round,
    months_to_rounds,
    ready_round,
    round_start_date,
    year_month,
)
from ubs_sim.enums import CostCenter, MachineStatus, StaffRole, WageClass
from ubs_sim.rules import (
    ROLE_COST_CENTER,
    RULES,
    TOTAL_ROUNDS,
    hourly_rate_eur,
    monthly_hours,
)


def test_rounds_run_from_january_year_1_to_february_year_4() -> None:
    assert TOTAL_ROUNDS == 38
    assert year_month(1) == (1, 1)
    assert year_month(8) == (1, 8)
    assert year_month(38) == (4, 2)
    with pytest.raises(ValueError):
        year_month(39)


def test_round_start_date() -> None:
    assert round_start_date(date(2027, 1, 1), 1) == date(2027, 1, 1)
    assert round_start_date(date(2027, 1, 1), 38) == date(2030, 2, 1)


def test_campaign_windows() -> None:
    assert [campaign_window(c) for c in (1, 2, 3)] == [(8, 14), (20, 26), (32, 38)]
    assert campaign_of(7) is None
    assert campaign_of(8) == 1
    assert campaign_of(14) == 1
    assert campaign_of(15) is None
    assert campaign_of(38) == 3


def test_delivery_and_ready_rounds() -> None:
    assert RULES.commissioning_months.value == 2
    assert delivery_round(1, 4) == 5
    assert delivery_round(3, 2.5) == 6  # 2.5 months rounds up to 3
    assert delivery_round(3, 0.1 + 0.2) == 4  # float noise does not add a round
    assert ready_round(5, 2) == 7  # commissioning counts from installation start
    assert ready_round(9, 2.5) == 12
    assert months_to_rounds(0) == 0


def test_installation_defaults_to_delivery(populated: FactoryState) -> None:
    machine = populated.machines[0]  # ordered round 1, lead 4, commissioning 2
    spec = populated.spec(machine.spec_id)
    assert machine.install_start_round is None
    assert machine.delivery_round(spec) == 5
    assert machine.install_round(spec) == 5
    assert machine.ready_round(spec) == 7


def test_machine_waits_in_storage_until_installation(populated_data: dict[str, Any]) -> None:
    populated_data["machines"][0]["install_start_round"] = 7  # delivered in round 5
    state = FactoryState.model_validate(populated_data)
    machine = state.machines[0]
    spec = state.spec(machine.spec_id)

    assert machine.delivery_round(spec) == 5
    assert machine.install_round(spec) == 7
    assert machine.ready_round(spec) == 9  # 2 months commissioning from installation
    assert [state.machine_status(machine, r) for r in (4, 5, 6, 7, 8, 9)] == [
        MachineStatus.ON_ORDER,
        MachineStatus.IN_STORAGE,
        MachineStatus.IN_STORAGE,
        MachineStatus.COMMISSIONING,
        MachineStatus.COMMISSIONING,
        MachineStatus.OPERATIONAL,
    ]
    assert FactoryState.from_yaml(state.to_yaml()) == state


def test_machine_status_progression(populated: FactoryState) -> None:
    machine = populated.machines[0]  # ordered round 1, lead 4, commissioning 2
    statuses = [populated.machine_status(machine, r) for r in (1, 4, 5, 6, 7, 20)]
    assert statuses == [
        MachineStatus.ON_ORDER,
        MachineStatus.ON_ORDER,
        MachineStatus.COMMISSIONING,
        MachineStatus.COMMISSIONING,
        MachineStatus.OPERATIONAL,
        MachineStatus.OPERATIONAL,
    ]


def test_default_commissioning_is_two_months(populated: FactoryState) -> None:
    spec = populated.machine_catalog[0]
    assert spec.commissioning_months.value == 2
    assert spec.commissioning_months.source == "SPEC.md#machines"


def test_wage_rates_in_eur() -> None:
    assert hourly_rate_eur(WageClass.BLUE_COLLAR) == pytest.approx(240 / 7.46)
    assert monthly_hours() == pytest.approx(1924 / 12)


# SPEC.md#staff-and-wages: who is paid from the capex budget and who from opex.
PROJECT_ROLES = {
    StaffRole.PROJECT_MANAGER,
    StaffRole.PROCESS_ENGINEER,
    StaffRole.AUTOMATION_OT_ENGINEER,
    StaffRole.CONTROLLER,
    StaffRole.DATA_ML_DEVELOPER,
    StaffRole.RISK_MANAGER,
    StaffRole.CONSULTANT,
}
OPERATIONS_ROLES = {
    StaffRole.MAINTENANCE_MANAGER,
    StaffRole.SHIFT_SUPERVISOR,
    StaffRole.OPERATOR,
}


def test_every_role_has_a_cost_center() -> None:
    assert set(StaffRole) == PROJECT_ROLES | OPERATIONS_ROLES
    assert not PROJECT_ROLES & OPERATIONS_ROLES


@pytest.mark.parametrize("role", sorted(PROJECT_ROLES))
def test_project_roles_are_paid_from_capex_budget(role: StaffRole) -> None:
    assert ROLE_COST_CENTER[role] is CostCenter.PROJECT


@pytest.mark.parametrize("role", sorted(OPERATIONS_ROLES))
def test_operations_roles_are_paid_from_opex(role: StaffRole) -> None:
    assert ROLE_COST_CENTER[role] is CostCenter.OPERATIONS


def test_staff_costs_by_cost_center(populated: FactoryState) -> None:
    operator = next(s for s in populated.staff if s.role == "operator")
    consultant = next(s for s in populated.staff if s.role == "consultant")

    assert operator.cost_center is CostCenter.OPERATIONS
    assert consultant.cost_center is CostCenter.PROJECT
    assert operator.monthly_cost_eur(5) == 0  # hired in round 6
    assert operator.monthly_cost_eur(6) == pytest.approx(240 * 1924 / 12 / 7.46)
    assert consultant.monthly_cost_eur(2) == pytest.approx(40 * 2000 / 7.46)
    assert populated.staff_cost_eur(9, CostCenter.OPERATIONS) == pytest.approx(
        operator.monthly_cost_eur(9)
    )


def test_straight_line_depreciation(populated: FactoryState) -> None:
    machine_entry = populated.ledger.capex_budget.entries[0]  # 850,000 EUR, 15 years, round 7
    assert machine_entry.depreciation_eur(6) == 0
    assert machine_entry.depreciation_eur(7) == pytest.approx(850_000 / (15 * 12))
    consultant_entry = populated.ledger.capex_budget.entries[-1]
    assert consultant_entry.depreciation_eur(9) == 0  # not capitalised


def test_ledger_totals(populated: FactoryState) -> None:
    ledger = populated.ledger
    assert ledger.capex_eur() == pytest.approx(850_000 + 820_000 + 10_723.86)
    assert ledger.capex_eur(2) == pytest.approx(10_723.86)
    assert ledger.opex_eur(8) == pytest.approx(5_158.18)
    # Everything is booked, so committed = booked + project wages to round 38.
    assert populated.committed_capex_eur() == pytest.approx(
        ledger.capex_eur() + populated.committed_wages_eur()
    )


def test_raw_material_value_is_locked() -> None:
    from ubs_sim.rules import raw_material_eur_per_t

    value = RULES.raw_material_dkk_per_t
    assert value.value == 1_000_000
    assert value.source == "SPEC.md#raw-material-value"
    assert raw_material_eur_per_t() == pytest.approx(134_048.26, abs=0.01)
