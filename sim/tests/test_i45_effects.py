"""Industry 4.5 effects (SPEC.md#industry-45-effects): each requirement changes how the
plant runs where it is covered, and the round report says what it saved."""

from __future__ import annotations

import copy
from datetime import timedelta
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import RoundReport, simulate_round
from ubs_sim.engine.coverage import coverage
from ubs_sim.engine.flow import MonthSim, line_rate, mtbf_h, mttr_h, rest_availability
from ubs_sim.engine.i45 import evaluate, reference_bottleneck
from ubs_sim.enums import FlowStage, I45Requirement, OpexCategory
from ubs_sim.models import MachineSpec

from .conftest import cleaner_spec, tagged

CLEANING = FlowStage.CLEANING_CALIBRATION


def _device(spec_id: str, category: str, reqs: list[str], **extra: Any) -> dict[str, Any]:
    """A small non-process spec: sensor, gateway, kit, MES or lab instrument."""
    spec = cleaner_spec(
        id=spec_id,
        model=spec_id,
        category=category,
        stage=None,
        capacity_t_per_h=None,
        oee=None,
        critical=False,
        industry45=reqs,
        power_kw=tagged(0.2),
        compressed_air_nm3_per_h=None,
        extraction_m3_per_h=None,
        height_m=tagged(1.0),
        price_eur=tagged(10_000),
        lead_time_months=tagged(1),
        maintenance_eur_per_year=tagged(1_200),
    )
    spec.update(extra)
    return spec


def _add(
    data: dict[str, Any],
    machine_id: str,
    spec: dict[str, Any],
    line: str | None = "L-CLEAN-1",
    zone: str = "Z-PROD",
    **extra: Any,
) -> None:
    data["machine_catalog"].append(spec)
    data["machines"].append(
        {
            "id": machine_id,
            "spec_id": spec["id"],
            "zone_id": zone,
            "line_id": line,
            "ordered_round": 1,
            "install_start_round": 5,  # after legacy cleaning leaves Z-PROD (round 4)
            **extra,
        }
    )


def _raw_lots(data: dict[str, Any], n: int = 6) -> None:
    data["sim_params"]["raw_supply_t_by_campaign"] = {c: tagged(0) for c in (1, 2, 3)}
    data["lots"] = [
        {
            "id": f"LOT-R{i}",
            "tons": 20.0,
            "raw_t": 20.0,
            "genetic_line": "GL-A",
            "origin": "FR",
            "status": "queued",
            "stage": "raw_receipt",
            "location_id": "BUF-RAW",
        }
        for i in range(n)
    ]


def _effect(report: RoundReport, name: str):
    return next((e for e in report.industry45_effects if e.effect == name), None)


@pytest.fixture
def base(populated_data: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(populated_data)
    _raw_lots(data)
    return data


# ---------------------------------------------------------------------- per step


def test_inline_quality_cuts_the_process_loss_where_it_is_covered(base: dict[str, Any]) -> None:
    _, plain = simulate_round(FactoryState.model_validate(base), seed=3)
    data = copy.deepcopy(base)
    _add(data, "M-INQ-1", _device("SPEC-INQ", "inline_sensor", ["inline_quality"]))
    state = FactoryState.model_validate(data)
    assert coverage(state).covers(CLEANING, I45Requirement.INLINE_QUALITY)
    _, report = simulate_round(state, seed=3)
    lost, lost_plain = (r.quality.sorted_out_raw_t[CLEANING] for r in (report, plain))
    assert lost == pytest.approx(lost_plain * 0.9, rel=1e-6)  # 5 % -> 4.5 % of good seed
    effect = _effect(report, "inline_quality")
    assert effect.where == ["cleaning_calibration"] and "good seed kept" in effect.detail
    assert f"{lost_plain - lost:,.1f} t" in effect.detail


def test_no_manual_entry_and_traceability_cut_operator_cost(base: dict[str, Any]) -> None:
    _, plain = simulate_round(FactoryState.model_validate(base), seed=3)
    data = copy.deepcopy(base)
    gateway = _device("SPEC-EDGE", "other", ["no_manual_entry", "lot_traceability"])
    _add(data, "M-EDGE-1", gateway)
    _, report = simulate_round(FactoryState.model_validate(data), seed=3)
    manual, trace = _effect(report, "no_manual_entry"), _effect(report, "lot_traceability")
    assert manual.saved_eur == pytest.approx(3 * trace.saved_eur)  # 3 % and 1 % of the crews
    staff = OpexCategory.OPERATIONS_STAFF
    saved = plain.economics.opex_by_category[staff] - report.economics.opex_by_category[staff]
    assert saved == pytest.approx(manual.saved_eur + trace.saved_eur, abs=0.02)


def test_energy_per_ton_cuts_the_steps_energy(base: dict[str, Any]) -> None:
    # The test cleaner meters energy per ton itself.
    _, metered = simulate_round(FactoryState.model_validate(base), seed=3)
    data = copy.deepcopy(base)
    data["machine_catalog"][0]["industry45"] = ["machine_data"]
    _, plain = simulate_round(FactoryState.model_validate(data), seed=3)
    kwh, kwh_plain = (r.step(CLEANING).energy_kwh for r in (metered, plain))
    assert kwh == pytest.approx(kwh_plain * 0.97)
    assert _effect(metered, "energy_per_ton").saved_eur > 0
    assert _effect(plain, "energy_per_ton") is None


# ---------------------------------------------------------------------- the whole plant


def test_erp_to_line_shortens_changeovers(base: dict[str, Any]) -> None:
    state = FactoryState.model_validate(base)
    spec = state.machine_catalog[0]
    params = state.sim_params
    rest = rest_availability(spec, CLEANING, params)
    assert rest_availability(spec, CLEANING, params, erp=True) == pytest.approx(
        1 - (1 - rest) * 0.75
    )
    assert line_rate(spec, CLEANING, params, erp=True) > line_rate(spec, CLEANING, params)
    data = copy.deepcopy(base)
    _add(data, "M-MES-1", _device("SPEC-MES", "other", ["erp_to_line"]), line=None)
    with_mes = FactoryState.model_validate(data)
    assert coverage(with_mes).erp
    _, report = simulate_round(with_mes, seed=3)
    assert _effect(report, "erp_to_line").where == ["cleaning_calibration"]


def test_predictive_maintenance_by_a_retrofit_kit(base: dict[str, Any]) -> None:
    data = copy.deepcopy(base)
    kit = _device("SPEC-CM", "other", ["predictive_maintenance"])
    _add(data, "M-CM-1", kit, monitors="M-CLEAN-1")
    state = FactoryState.model_validate(data)
    assert coverage(state).monitored == {"M-CLEAN-1"}
    sim = MonthSim(state, seed=3)
    machine = state.machines[0]
    spec = state.machine_catalog[0]
    assert sim._mtbf(machine, spec, CLEANING) == pytest.approx(
        mtbf_h(spec, CLEANING, state.sim_params) * 1.5
    )
    assert sim._mttr(machine, spec) == pytest.approx(mttr_h(spec, state.sim_params) * 0.75)
    # Changeovers are unchanged, so the line's rate stays; it only stops less often.
    assert sim.lines[CLEANING][0].rate == pytest.approx(line_rate(spec, CLEANING, state.sim_params))
    month = MonthSim(state, seed=3).run()
    met = {s.requirement: s for s in evaluate(state, month, CLEANING)}
    assert met[I45Requirement.PREDICTIVE_MAINTENANCE].met
    _, report = simulate_round(state, seed=3)
    effect = _effect(report, "predictive_maintenance")
    assert effect.where == ["M-CLEAN-1"]
    assert effect.saved_eur == pytest.approx(25_000 / 12 * 0.10, abs=0.01)  # its maintenance


def test_a_kit_must_monitor_a_process_machine_and_list_the_requirement(
    base: dict[str, Any],
) -> None:
    data = copy.deepcopy(base)
    _add(data, "M-CM-1", _device("SPEC-CM", "other", []), monitors="M-CLEAN-1")
    with pytest.raises(ValueError, match="does not list predictive_maintenance"):
        FactoryState.model_validate(data)
    data = copy.deepcopy(base)
    kit = _device("SPEC-CM", "other", ["predictive_maintenance"])
    _add(data, "M-CM-1", kit, monitors="M-NONE")
    with pytest.raises(ValueError, match="monitors unknown machine"):
        FactoryState.model_validate(data)
    with pytest.raises(ValueError, match="only lab instruments have rapid_test_steps"):
        MachineSpec.model_validate(cleaner_spec(rapid_test_steps=["cleaning_calibration"]))


# ---------------------------------------------------------------------- the laboratory


def test_the_labs_rapid_tests_shorten_the_hold(base: dict[str, Any]) -> None:
    data = copy.deepcopy(base)
    _raw_lots(data, n=1)
    zones = data["site"]["zones"]
    next(z for z in zones if z["id"] == "Z-WH")["area_m2"] = tagged(2300)
    zones.append(
        {
            "id": "Z-LAB",
            "name": "Lab",
            "kind": "analysis_lab",
            "building_id": "B-MAIN",
            "area_m2": tagged(100),
        }
    )
    xray = _device("SPEC-XRAY", "lab_instrument", [], rapid_test_steps=["cleaning_calibration"])
    _add(data, "M-XRAY-1", xray, line=None, zone="Z-LAB")
    state, report = simulate_round(FactoryState.model_validate(data), seed=3)
    lot = next(x for x in state.lots if x.id == "LOT-R0")
    tests = [t for t in lot.test_history if t.after_stage is CLEANING]
    assert tests and all(t.completed - t.started == timedelta(days=12) for t in tests)
    effect = _effect(report, "rapid_tests")
    assert effect.where == ["cleaning_calibration"] and "1 lot(s) released early" in effect.detail


# ---------------------------------------------------------------------- requirement 5, idle


def test_reference_bottleneck_for_a_round_where_nothing_runs(greenfield: FactoryState) -> None:
    def ref(history: dict[int, str], round_: int):
        state = greenfield.model_copy(
            update={"bottleneck_by_round": {r: FlowStage(s) for r, s in history.items()}}
        )
        return reference_bottleneck(state, round_)

    coating, palletizing = "coating", "palletizing"
    c2 = {20: "cleaning_calibration", 21: "cleaning_calibration", 22: coating, 26: palletizing}
    assert ref(c2, 28) == (CLEANING, "campaign 2's most frequent bottleneck")
    assert ref({20: "cleaning_calibration", 21: coating}, 27)[0] is FlowStage.COATING  # a tie
    c1 = {10: "grinding", 11: "grinding", 12: "cleaning_calibration"}
    assert ref(c1, 16) == (FlowStage.GRINDING, "campaign 1's most frequent bottleneck")
    assert ref({**c1, 20: coating}, 20)[0] is FlowStage.GRINDING  # only rounds played so far
    assert ref({3: coating}, 5) == (FlowStage.COATING, "the last known bottleneck")
    assert ref({}, 5) == (None, "")


def test_requirement_5_holds_in_a_round_where_nothing_runs(base: dict[str, Any]) -> None:
    """Round 9 with no lots: nothing runs, so there is no bottleneck. Requirement 5 is
    judged on campaign 1's bottleneck so far (cleaning, round 8)."""
    data = copy.deepcopy(base)
    data["lots"] = []
    data["bottleneck_by_round"] = {8: "cleaning_calibration"}
    state, report = simulate_round(FactoryState.model_validate(data), seed=3)
    assert report.bottleneck is None and 9 not in state.bottleneck_by_round
    req5 = next(
        s for s in report.industry45 if s.requirement is I45Requirement.PREDICTIVE_MAINTENANCE
    )
    assert not req5.met and "M-CLEAN-1" in req5.reason
    assert "campaign 1's most frequent bottleneck, cleaning_calibration" in req5.reason
    kit = _device("SPEC-CM", "other", ["predictive_maintenance"])
    _add(data, "M-CM-1", kit, monitors="M-CLEAN-1")
    _, report = simulate_round(FactoryState.model_validate(data), seed=3)
    req5 = next(
        s for s in report.industry45 if s.requirement is I45Requirement.PREDICTIVE_MAINTENANCE
    )
    assert req5.met


def test_each_rounds_bottleneck_is_kept_in_the_state(base: dict[str, Any]) -> None:
    state, report = simulate_round(FactoryState.model_validate(base), seed=3)
    assert report.bottleneck is not None
    assert state.bottleneck_by_round == {9: report.bottleneck}
    again = FactoryState.model_validate_json(state.model_dump_json())  # saved and loaded
    assert again.bottleneck_by_round == {9: report.bottleneck}
