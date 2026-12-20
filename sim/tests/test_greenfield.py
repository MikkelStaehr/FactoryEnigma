"""The greenfield starting scenario loads, validates and round-trips."""

from __future__ import annotations

import pytest

from ubs_sim import FactoryState
from ubs_sim.enums import LOCKED_STAGES, YEAR_ROUND_STAGES, CostCenter, FlowStage, LotStatus
from ubs_sim.rules import CORE_TEAM, hourly_rate_dkk

from .conftest import GREENFIELD_PATH


def test_loads_and_validates(greenfield: FactoryState) -> None:
    assert greenfield.scenario == "greenfield_start"
    assert greenfield.current_round == 1
    assert (greenfield.start_date.month, greenfield.start_date.day) == (1, 1)


def test_budget_is_30_million_and_untouched(greenfield: FactoryState) -> None:
    budget = greenfield.ledger.capex_budget
    assert budget.budget_eur.value == 30_000_000
    assert budget.budget_eur.source == "SPEC.md#greenfield-and-budget"
    assert budget.spent_eur == 0
    assert budget.remaining_eur == 30_000_000
    assert greenfield.ledger.opex == []
    # Hiring commits the core team's wages to the end of the game (38 rounds).
    core_monthly = (500 + 3 * 350) * 1924 / 12 / 7.46
    assert greenfield.committed_wages_eur() == pytest.approx(38 * core_monthly)
    assert greenfield.committed_capex_eur() == pytest.approx(38 * core_monthly)


def test_core_team_is_hired(greenfield: FactoryState) -> None:
    assert sorted(s.role for s in greenfield.staff) == sorted(CORE_TEAM)
    for member in greenfield.staff:
        assert member.hired_round == 1
        assert member.cost_center is CostCenter.PROJECT
        assert member.hourly_rate_dkk == hourly_rate_dkk(member.wage_class)


def test_core_team_monthly_cost(greenfield: FactoryState) -> None:
    # 1 x management (500 DKK/h) + 3 x white collar (350 DKK/h), 1,924 h/year, 7.46 DKK/EUR
    expected = (500 + 3 * 350) * 1924 / 12 / 7.46
    assert greenfield.staff_cost_eur(1) == pytest.approx(expected)
    assert greenfield.staff_cost_eur(1, CostCenter.OPERATIONS) == 0


def test_factory_is_empty(greenfield: FactoryState) -> None:
    assert greenfield.machine_catalog == []
    assert greenfield.machines == []
    assert greenfield.buffers == []
    assert greenfield.utilities.units == []
    assert all(step.lines == [] for step in greenfield.process_steps)


def test_opening_stock_is_pelleted_seed_from_the_last_campaign(greenfield: FactoryState) -> None:
    stock = greenfield.sim_params.opening_stock_raw_t
    assert stock.value == 3300 and stock.is_todo
    assert all(lot.id.startswith("STOCK-") for lot in greenfield.lots)
    assert sum(lot.intake_raw_t for lot in greenfield.lots) == pytest.approx(stock.value)
    p = greenfield.sim_params
    for lot in greenfield.lots:
        assert lot.status is LotStatus.STORED and lot.stage is FlowStage.PELLETING
        assert lot.location_id is None  # today's storage while pelleting runs on legacy
        assert 1 <= lot.intake_raw_t <= 35
        assert lot.purchase_eur is None  # bought before the game
        # Today's yield to pelleting, then pelleting's mass; today's process loss.
        pelleted = lot.intake_raw_t * p.yield_to_pelleting(legacy=True) * 3.0
        assert lot.tons == pytest.approx(pelleted, abs=0.01)
        kept = (1 - p.seed_loss(FlowStage.CLEANING_CALIBRATION, legacy=True)) * (
            1 - p.seed_loss(FlowStage.GRINDING, legacy=True)
        )
        assert lot.raw_t == pytest.approx(lot.intake_raw_t * kept)


def test_raw_seed_is_contracted_per_campaign(greenfield: FactoryState) -> None:
    supply = greenfield.sim_params.raw_supply_t_by_campaign
    assert {c: f.value for c, f in supply.items()} == {1: 3300, 2: 6600, 3: 6600}
    assert all(f.is_estimate for f in supply.values())


def test_every_process_step_has_an_unscheduled_legacy_line(greenfield: FactoryState) -> None:
    assert {s.stage for s in greenfield.process_steps} == LOCKED_STAGES
    for step in greenfield.process_steps:
        assert step.legacy is not None
        # Campaign steps are calibrated (SPEC.md#calibration); year-round steps carry
        # today's 3,300 t over 12 months.
        expected = 3300 if step.stage in YEAR_ROUND_STAGES else 4250
        assert step.legacy.capacity_t_per_campaign.value == expected
        assert step.legacy.capacity_t_per_campaign.is_estimate
        assert step.legacy.removal_round is None
        assert step.legacy.operational_in(1)
    assert greenfield.step(FlowStage.STEEPING).optional


def test_germination_holds_are_14_days_with_parallel_tests(greenfield: FactoryState) -> None:
    assert [h.after_stage for h in greenfield.germination_holds] == [
        FlowStage.CLEANING_CALIBRATION,
        FlowStage.GRINDING,
        FlowStage.STEEPING,
        FlowStage.PELLETING,
        FlowStage.COATING,
    ]
    for hold in greenfield.germination_holds:
        assert sorted(t.duration_days.value for t in hold.tests) == [7, 7, 14, 14]
        assert hold.parallel
        assert hold.test_days == 14
        assert hold.hold_days.value == 14  # a parameter that investments may reduce later
        # UBS confirmed that the tests run in parallel while the lot stands still; LAB
        # has still to confirm which transitions are tested.
        assert hold.hold_days.source == "SPEC.md#answers-from-ubs"
        assert hold.basis.is_todo and "LAB" in (hold.basis.estimate or "")


def test_site_figures_are_todo_estimates(greenfield: FactoryState) -> None:
    open_items = greenfield.open_estimates()
    assert open_items, "site placeholders must be listed as open estimates"
    assert all(
        path.startswith(("site.", "process_steps[", "germination_holds[", "sim_params."))
        for path in open_items
    )
    assert "site.plot.width_m" in open_items
    assert "site.buildings[0].ceiling_height_m" in open_items
    assert greenfield.site.plot.area_m2 >= greenfield.site.buildings[0].footprint_m2


def test_no_utility_demand_or_capacity(greenfield: FactoryState) -> None:
    assert all(balance == (0, 0) for balance in greenfield.utility_balance().values())


def test_yaml_round_trip(greenfield: FactoryState, tmp_path) -> None:
    out = tmp_path / "state.yaml"
    greenfield.save(out)
    reloaded = FactoryState.load(out)
    assert reloaded == greenfield
    assert reloaded.to_yaml() == greenfield.to_yaml()


def test_populated_state_round_trips(populated: FactoryState) -> None:
    reloaded = FactoryState.from_yaml(populated.to_yaml())
    assert reloaded == populated


def test_scenario_file_is_where_the_spec_says() -> None:
    assert GREENFIELD_PATH.name == "greenfield_start.yaml"
    assert GREENFIELD_PATH.parent.name == "data"
