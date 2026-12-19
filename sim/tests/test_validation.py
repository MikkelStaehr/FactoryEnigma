"""Hard validation rules (SPEC.md#model-validation-rules)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from ubs_sim import FactoryState
from ubs_sim.enums import FlowStage, MachineStatus, UtilityKind

from .conftest import cleaner_spec, move_cleaner_to_new_hall, step_data, tagged


def assert_invalid(data: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        FactoryState.model_validate(data)


def test_populated_state_is_valid(populated: FactoryState) -> None:
    machine = populated.machines[0]
    assert populated.machine_status(machine) is MachineStatus.OPERATIONAL
    capacity, demand = populated.utility_balance()[UtilityKind.POWER]
    assert (capacity, demand) == (500, 45)


# ------------------------------------------------------------------ lines and steps


def test_max_two_lines_per_step(greenfield_data: dict[str, Any]) -> None:
    step_data(greenfield_data, "pelleting")["lines"] = [{"id": f"L-PEL-{i}"} for i in (1, 2, 3)]
    assert_invalid(greenfield_data, "at most 2 lines per process step")


def test_two_lines_are_allowed(greenfield_data: dict[str, Any]) -> None:
    step_data(greenfield_data, "pelleting")["lines"] = [{"id": "L-PEL-1"}, {"id": "L-PEL-2"}]
    FactoryState.model_validate(greenfield_data)


def test_every_process_step_must_be_present(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["process_steps"] = [
        s for s in greenfield_data["process_steps"] if s["stage"] != "grinding"
    ]
    assert_invalid(greenfield_data, "missing process steps: grinding")


def test_process_step_appears_once(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["process_steps"].append({"stage": "grinding"})
    assert_invalid(greenfield_data, "process step 'grinding' appears more than once")


def test_buffer_stage_is_not_a_process_step(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["process_steps"].append({"stage": "storage"})
    assert_invalid(greenfield_data, "buffer/storage stage, not a process step")


# ------------------------------------------------------------------ budget


def test_capex_entries_may_not_exceed_budget(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["ledger"]["capex_budget"]["entries"] = [
        {"round": 1, "category": "construction", "amount_eur": 30_000_001, "description": "Hall"}
    ]
    assert_invalid(greenfield_data, "capex budget exceeded")


def test_capex_entries_up_to_budget_are_allowed(greenfield_data: dict[str, Any]) -> None:
    reserve = FactoryState.model_validate(greenfield_data).committed_wages_eur()
    greenfield_data["ledger"]["capex_budget"]["entries"] = [
        {
            "round": 1,
            "category": "construction",
            "amount_eur": 30_000_000 - reserve,
            "description": "Hall",
        }
    ]
    state = FactoryState.model_validate(greenfield_data)
    assert state.ledger.capex_budget.remaining_eur == pytest.approx(reserve)


def test_budget_keeps_a_reserve_for_project_wages(greenfield_data: dict[str, Any]) -> None:
    # 30 M of booked capex leaves nothing for the core team's wages to round 38.
    greenfield_data["ledger"]["capex_budget"]["entries"] = [
        {"round": 1, "category": "construction", "amount_eur": 30_000_000, "description": "Hall"}
    ]
    assert_invalid(greenfield_data, "project wages to round 38")


def test_ordered_but_unbooked_machines_count_against_budget(
    populated_data: dict[str, Any],
) -> None:
    populated_data["machine_catalog"].append(
        cleaner_spec(id="SPEC-HUGE", price_eur=tagged(29_000_000))
    )
    populated_data["process_steps"][0]["lines"].append({"id": "L-CLEAN-2"})
    populated_data["machines"].append(
        {
            "id": "M-HUGE",
            "spec_id": "SPEC-HUGE",
            "zone_id": "Z-PROD",
            "line_id": "L-CLEAN-2",
            "ordered_round": 9,
        }
    )
    assert_invalid(populated_data, "committed capex .* exceeds the budget")


def test_opex_is_not_paid_from_the_budget(populated_data: dict[str, Any]) -> None:
    populated_data["ledger"]["opex"].append(
        {
            "round": 9,
            "category": "raw_material",
            "amount_eur": 50_000_000,
            "description": "Raw seed",
        }
    )
    state = FactoryState.model_validate(populated_data)
    assert state.ledger.opex_eur() > state.ledger.capex_budget.budget_eur.value


# ------------------------------------------------------------------ staff


def test_hourly_rate_must_match_wage_class(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["staff"][1]["hourly_rate_dkk"] = 400
    assert_invalid(greenfield_data, "hourly rate for white_collar is 350 DKK")


def test_wage_class_must_match_role(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["staff"][0]["wage_class"] = "white_collar"
    greenfield_data["staff"][0]["hourly_rate_dkk"] = 350
    assert_invalid(greenfield_data, "role project_manager has wage class management")


def test_consultant_needs_paid_hours(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["staff"].append(
        {
            "id": "S-C",
            "role": "consultant",
            "wage_class": "consultant",
            "hourly_rate_dkk": 2000,
            "hired_round": 1,
        }
    )
    assert_invalid(greenfield_data, "needs hours_per_month")


def test_staff_cannot_be_hired_in_the_future(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["staff"][0]["hired_round"] = 2
    assert_invalid(greenfield_data, "hired in the future")


# ------------------------------------------------------------------ machines


def test_machine_references_must_resolve(populated_data: dict[str, Any]) -> None:
    populated_data["machines"][0]["spec_id"] = "NOPE"
    populated_data["machines"][0]["zone_id"] = "NOWHERE"
    with pytest.raises(ValidationError) as exc:
        FactoryState.model_validate(populated_data)
    assert "unknown spec 'NOPE'" in str(exc.value)
    assert "unknown zone 'NOWHERE'" in str(exc.value)


def test_machine_must_sit_on_a_line_of_its_stage(populated_data: dict[str, Any]) -> None:
    step_data(populated_data, "grinding")["lines"] = [{"id": "L-GRIND-1"}]
    populated_data["machines"][0]["line_id"] = "L-GRIND-1"
    assert_invalid(populated_data, "built for cleaning_calibration but sits on a grinding line")


def test_atex_rating_must_cover_zone(populated_data: dict[str, Any]) -> None:
    populated_data["site"]["zones"][0]["atex_zone"] = "zone_21"  # machine is rated zone_22
    assert_invalid(populated_data, "rated zone_22 but zone 'Z-PROD' is classified zone_21")


def test_machine_must_fit_under_ceiling(populated_data: dict[str, Any]) -> None:
    populated_data["machine_catalog"][0]["height_m"] = tagged(12)
    assert_invalid(populated_data, "taller than the clear height")


def test_lab_instrument_must_stand_in_analysis_lab(populated_data: dict[str, Any]) -> None:
    populated_data["machine_catalog"].append(
        cleaner_spec(id="SPEC-CT", category="lab_instrument", stage=None, capacity_t_per_h=None)
    )
    populated_data["machines"].append({"id": "M-CT", "spec_id": "SPEC-CT", "zone_id": "Z-PROD"})
    assert_invalid(populated_data, "must stand in an analysis_lab zone")


def test_process_machine_needs_capacity() -> None:
    from ubs_sim.models import MachineSpec

    with pytest.raises(ValidationError, match="must have capacity_t_per_h"):
        MachineSpec.model_validate(cleaner_spec(capacity_t_per_h=None))


# ------------------------------------------------------------------ legacy equipment


# The cleaner in the populated fixture is ordered in round 1, delivered (installation
# starts) in round 5 and operational from round 7. Legacy cleaning stands in Z-PROD.


def set_cleaning_removal(data: dict[str, Any], removal_round: int | None) -> None:
    step_data(data, "cleaning_calibration")["legacy"]["removal_round"] = removal_round


def test_same_zone_installation_must_wait_until_after_removal(
    populated_data: dict[str, Any],
) -> None:
    set_cleaning_removal(populated_data, 5)  # installs on delivery, in the removal round
    assert_invalid(
        populated_data,
        "installed in round 5 in zone 'Z-PROD'.*installation can start in round 6",
    )


def test_same_zone_installation_after_removal_is_allowed(populated_data: dict[str, Any]) -> None:
    set_cleaning_removal(populated_data, 4)
    FactoryState.model_validate(populated_data)


def test_same_zone_machine_may_wait_in_storage_until_after_removal(
    populated_data: dict[str, Any],
) -> None:
    set_cleaning_removal(populated_data, 6)  # delivered in round 5, before removal
    populated_data["machines"][0]["install_start_round"] = 7
    state = FactoryState.model_validate(populated_data)
    assert state.machine_status(state.machines[0], 5) is MachineStatus.IN_STORAGE
    assert state.machine_status(state.machines[0], 9) is MachineStatus.OPERATIONAL


def test_same_zone_install_start_in_removal_round_is_rejected(
    populated_data: dict[str, Any],
) -> None:
    set_cleaning_removal(populated_data, 6)
    populated_data["machines"][0]["install_start_round"] = 6
    assert_invalid(
        populated_data,
        "installed in round 6 in zone 'Z-PROD'.*installation can start in round 7",
    )


def test_install_start_cannot_precede_delivery(populated_data: dict[str, Any]) -> None:
    populated_data["machines"][0]["install_start_round"] = 4  # delivered in round 5
    assert_invalid(populated_data, "install_start_round 4 is before delivery in round 5")


def test_install_start_requires_an_order(populated_data: dict[str, Any]) -> None:
    populated_data["machines"][0]["ordered_round"] = None
    populated_data["machines"][0]["install_start_round"] = 7
    assert_invalid(populated_data, "install_start_round requires ordered_round")


def test_other_zone_may_commission_in_parallel(populated_data: dict[str, Any]) -> None:
    move_cleaner_to_new_hall(populated_data)
    set_cleaning_removal(populated_data, 7)  # commissioned in rounds 5-6 while legacy runs
    state = FactoryState.model_validate(populated_data)
    assert state.machine_status(state.machines[0], 5) is MachineStatus.COMMISSIONING
    assert state.step(FlowStage.CLEANING_CALIBRATION).legacy.operational_in(6)


def test_other_zone_still_cannot_produce_before_removal(populated_data: dict[str, Any]) -> None:
    move_cleaner_to_new_hall(populated_data)
    set_cleaning_removal(populated_data, 8)
    assert_invalid(populated_data, "ready in round 7, but legacy cleaning_calibration runs")


def test_legacy_zone_must_exist(greenfield_data: dict[str, Any]) -> None:
    step_data(greenfield_data, "coating")["legacy"]["zone_id"] = "Z-GONE"
    assert_invalid(greenfield_data, "legacy coating line references unknown zone 'Z-GONE'")


def test_ordering_requires_scheduled_legacy_removal(populated_data: dict[str, Any]) -> None:
    step_data(populated_data, "cleaning_calibration")["legacy"]["removal_round"] = None
    assert_invalid(populated_data, "removal_round is not scheduled")


def test_planned_machine_does_not_need_removal_round(populated_data: dict[str, Any]) -> None:
    step_data(populated_data, "cleaning_calibration")["legacy"]["removal_round"] = None
    populated_data["machines"][0]["ordered_round"] = None
    populated_data["ledger"]["capex_budget"]["entries"] = []
    FactoryState.model_validate(populated_data)


# ------------------------------------------------------------------ utilities


def test_machine_without_utility_capacity_waits(populated_data: dict[str, Any]) -> None:
    populated_data["utilities"]["units"][0]["capacity"] = tagged(40)  # cleaner needs 45 kW
    state = FactoryState.model_validate(populated_data)  # not a validation error
    assert state.machine_status(state.machines[0]) is MachineStatus.WAITING_FOR_UTILITIES
    assert state.utility_shortfalls() == {"M-CLEAN-1": [UtilityKind.POWER]}


def test_machine_ordered_without_utilities_is_valid(populated_data: dict[str, Any]) -> None:
    # No utilities at all: the cleaner commissions as normal (rounds 5-6) and then
    # waits for utility capacity instead of making the state invalid.
    populated_data["utilities"]["units"] = []
    populated_data["ledger"]["capex_budget"]["entries"] = populated_data["ledger"]["capex_budget"][
        "entries"
    ][:1]
    populated_data["current_round"] = 5
    populated_data["ledger"]["opex"] = []
    populated_data["staff"] = [s for s in populated_data["staff"] if s["hired_round"] <= 5]
    state = FactoryState.model_validate(populated_data)
    machine = state.machines[0]
    assert state.machine_status(machine, 6) is MachineStatus.COMMISSIONING
    assert state.machine_status(machine, 7) is MachineStatus.WAITING_FOR_UTILITIES


def test_utilities_go_to_the_machine_commissioned_first(populated_data: dict[str, Any]) -> None:
    # A second cleaner, ordered one round later, does not get the 500 kW that is left
    # after the first one if it needs more than that.
    populated_data["machine_catalog"].append(
        cleaner_spec(id="SPEC-BIG", power_kw=tagged(480), price_eur=tagged(100_000))
    )
    populated_data["process_steps"][0]["lines"].append({"id": "L-CLEAN-2"})
    populated_data["machines"].append(
        {
            "id": "M-CLEAN-2",
            "spec_id": "SPEC-BIG",
            "zone_id": "Z-PROD",
            "line_id": "L-CLEAN-2",
            "ordered_round": 2,
        }
    )
    state = FactoryState.model_validate(populated_data)
    assert state.utility_shortfalls() == {
        "M-CLEAN-1": [],
        "M-CLEAN-2": [UtilityKind.POWER],
    }


def test_machine_cannot_be_installed_before_its_building(populated_data: dict[str, Any]) -> None:
    move_cleaner_to_new_hall(populated_data)
    populated_data["site"]["buildings"][1]["construction_months"] = tagged(6)  # ready round 7
    assert_invalid(populated_data, "installed in round 5, but building 'B-NEW' is ready in round 7")


# ------------------------------------------------------------------ lots, buffers, ledger


def test_lot_location_must_exist(populated_data: dict[str, Any]) -> None:
    populated_data["lots"][0]["location_id"] = "BUF-MISSING"
    assert_invalid(populated_data, "unknown location 'BUF-MISSING'")


def test_lines_and_buffers_cannot_share_ids(populated_data: dict[str, Any]) -> None:
    populated_data["buffers"][0]["id"] = "L-CLEAN-1"
    populated_data["lots"][0]["location_id"] = "L-CLEAN-1"
    assert_invalid(populated_data, "used by both a line and a buffer")


def test_buffer_must_point_forward_in_the_flow(populated_data: dict[str, Any]) -> None:
    populated_data["buffers"][1]["from_stage"] = "coating"
    assert_invalid(populated_data, "must come before to_stage")


def test_ledger_cannot_post_in_the_future(populated_data: dict[str, Any]) -> None:
    populated_data["ledger"]["opex"][0]["round"] = 10
    assert_invalid(populated_data, "after the current round")


def test_unknown_fields_are_rejected(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["site"]["plot"]["colour"] = "green"
    assert_invalid(greenfield_data, "Extra inputs are not permitted")


def test_site_zones_must_fit_building(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["site"]["zones"][0]["area_m2"] = tagged(9000)
    assert_invalid(greenfield_data, "exceed its footprint")


def test_start_date_must_be_first_of_january(greenfield_data: dict[str, Any]) -> None:
    greenfield_data["start_date"] = "2027-02-01"
    assert_invalid(greenfield_data, "start_date must be 1 January")


def test_legacy_removal_after_round_19_is_invalid(greenfield_data: dict[str, Any]) -> None:
    step_data(greenfield_data, "coating")["legacy"]["removal_round"] = 20
    assert_invalid(greenfield_data, "legacy lines must be removed by round 19")


def test_after_round_19_every_legacy_line_has_a_removal_round(
    greenfield_data: dict[str, Any],
) -> None:
    greenfield_data["current_round"] = 20
    assert_invalid(greenfield_data, "has no removal_round after round 19")
