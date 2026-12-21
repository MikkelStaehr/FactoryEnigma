"""Simulator: one round at a time (SPEC.md#simulation)."""

from __future__ import annotations

import copy
import json
import random
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.cli import main
from ubs_sim.engine import RoundReport, campaign_results, run, run_many, simulate_round
from ubs_sim.engine.flow import LineRunner, MonthResult
from ubs_sim.engine.i45 import evaluate
from ubs_sim.engine.shifts import Schedule, crews, working_schedule
from ubs_sim.enums import (
    LINE_STAGES,
    LOCKED_STAGES,
    CapexCategory,
    FlowStage,
    I45Requirement,
    LotStatus,
    MachineStatus,
    OpexCategory,
)
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE

from .conftest import GREENFIELD_PATH, move_cleaner_to_new_hall, step_data, tagged

CLEANING = FlowStage.CLEANING_CALIBRATION
CORE_MONTHLY_EUR = (500 + 3 * 350) * 1924 / 12 / 7.46
OPERATOR_MONTHLY_EUR = 240 * 1924 / 12 / 7.46


def raw_lot(lot_id: str, tons: float = 20.0, location: str | None = None) -> dict[str, Any]:
    return {
        "id": lot_id,
        "tons": tons,
        "raw_t": tons,
        "genetic_line": "GL-01",
        "origin": "FR",
        "status": "queued",
        "stage": "raw_receipt",
        "location_id": location,
        "needs_steeping": False,
    }


def no_supply(data: dict[str, Any]) -> dict[str, Any]:
    data["sim_params"]["raw_supply_t_by_campaign"] = {c: tagged(0) for c in (1, 2, 3)}
    return data


def retire_legacy(data: dict[str, Any], round_: int = LEGACY_REMOVAL_DEADLINE) -> None:
    """Give every unscheduled legacy line a removal round (needed after round 19)."""
    for step in data["process_steps"]:
        if step["legacy"] is not None and step["legacy"]["removal_round"] is None:
            step["legacy"]["removal_round"] = round_


def at_round(state: FactoryState, round_: int) -> FactoryState:
    data = state.model_dump()
    data["current_round"] = round_
    if round_ > LEGACY_REMOVAL_DEADLINE:
        retire_legacy(data)
    return FactoryState.model_validate(data)


def lot_by_id(state: FactoryState, lot_id: str):
    return next(lot for lot in state.lots if lot.id == lot_id)


# ------------------------------------------------------------------ API and determinism


def test_round_advances_and_leaves_the_input_untouched(greenfield: FactoryState) -> None:
    before = greenfield.to_yaml()
    new_state, report = simulate_round(greenfield, seed=1)
    assert greenfield.to_yaml() == before
    assert new_state.current_round == 2
    assert report.round == 1 and (report.year, report.month) == (1, 1)


def test_same_seed_gives_the_same_run(greenfield: FactoryState) -> None:
    start = at_round(greenfield, 8)
    state_a, a = run(start, 3, seed=11)
    state_b, b = run(start, 3, seed=11)
    assert [r.model_dump_json() for r in a] == [r.model_dump_json() for r in b]
    assert state_a.to_yaml() == state_b.to_yaml()
    _, c = run(start, 3, seed=12)
    assert [r.raw_arrived_t for r in a] != [r.raw_arrived_t for r in c]


def test_report_round_trips_through_json(greenfield: FactoryState) -> None:
    _, report = simulate_round(at_round(greenfield, 8), seed=1)
    assert RoundReport.model_validate_json(report.model_dump_json()) == report


def test_game_ends_after_round_38(greenfield: FactoryState) -> None:
    final, report = simulate_round(at_round(greenfield, 38))
    assert final.game_over and report.game_over and final.current_round == 38
    assert final.committed_wages_eur() == 0
    with pytest.raises(ValueError, match="game is over"):
        simulate_round(final)


# ------------------------------------------------------------------ decisions


def test_decision_over_budget_is_rejected_and_the_rest_applied(greenfield: FactoryState) -> None:
    hall = {
        "id": "B-NEW",
        "name": "New process hall",
        "existing": False,
        "width_m": tagged(40),
        "depth_m": tagged(30),
        "ceiling_height_m": tagged(12),
        "price_eur": tagged(29_500_000),
        "construction_months": tagged(6),
        "useful_life_years": tagged(30),
    }
    decisions = [
        {"action": "schedule_removal", "stage": "cleaning_calibration", "removal_round": 12},
        {"action": "add_building", "building": hall},
        {"action": "hire", "staff_id": "S-DATA", "role": "data_ml_developer"},
    ]
    new_state, report = simulate_round(greenfield, decisions, seed=1)
    assert [d.index for d in report.accepted_decisions] == [0, 2]
    [rejected] = report.rejected_decisions
    assert rejected.index == 1 and rejected.action == "add_building"
    assert "exceeds the budget" in rejected.detail
    assert new_state.step(CLEANING).legacy.removal_round == 12
    assert any(s.id == "S-DATA" for s in new_state.staff)
    assert all(b.id != "B-NEW" for b in new_state.site.buildings)


def test_invalid_decisions_are_rejected_with_a_reason(greenfield: FactoryState) -> None:
    decisions = [
        {"action": "teleport"},
        {"action": "hire", "staff_id": "S-OP", "role": "operator"},
        {"action": "schedule_removal", "stage": "storage", "removal_round": 5},
        {"action": "order_machine", "machine_id": "M-X", "spec_id": "NOPE", "zone_id": "Z-PROD"},
        {"action": "set_intake_cutoff", "campaign": 1, "days_before_end": 30},
    ]
    new_state, report = simulate_round(greenfield, decisions)
    assert [d.index for d in report.rejected_decisions] == [0, 1, 2, 3]
    assert "operators are not hired" in report.rejected_decisions[1].detail
    assert "unknown machine spec" in report.rejected_decisions[3].detail
    assert [d.index for d in report.accepted_decisions] == [4]
    assert new_state.intake_cutoff_days(1) == 30


def test_order_is_rejected_until_legacy_removal_is_scheduled(
    greenfield: FactoryState, populated: FactoryState
) -> None:
    spec = populated.machine_catalog[0].model_dump(mode="json")
    order = {
        "action": "order_machine",
        "machine_id": "M-CLEAN-1",
        "spec_id": spec["id"],
        "zone_id": "Z-PROD",
        "line_id": "L-CLEAN-1",
    }
    decisions = [
        {"action": "add_machine_spec", "spec": spec},
        {"action": "add_line", "stage": "cleaning_calibration", "line": {"id": "L-CLEAN-1"}},
        order,
    ]
    _, report = simulate_round(greenfield, decisions)
    assert [d.index for d in report.accepted_decisions] == [0, 1]
    assert "removal_round is not scheduled" in report.rejected_decisions[0].detail


# ------------------------------------------------------------------ flow


def test_raw_material_arrives_in_batches_of_1_to_35_t(greenfield: FactoryState) -> None:
    state, report = simulate_round(at_round(greenfield, 8), seed=4)
    arrived = [lot for lot in state.lots if lot.id.startswith("L08-")]
    assert arrived and all(1 <= lot.intake_raw_t <= 35 for lot in arrived)
    # Contracted: campaign 1 = 3,300 t, August = 30 %.
    assert report.raw_arrived_t == pytest.approx(0.30 * 3300, abs=0.1)  # lots kept to 1 kg


def test_lot_is_held_14_days_after_each_tested_step(greenfield_data: dict[str, Any]) -> None:
    data = no_supply(greenfield_data)
    data["current_round"] = 8
    data["lots"] = [raw_lot("LOT-A")]
    state, _ = simulate_round(FactoryState.model_validate(data), seed=1)
    lot = lot_by_id(state, "LOT-A")
    cleaning = [t for t in lot.test_history if t.after_stage is CLEANING]
    assert len(cleaning) == 4
    # Every test checks the germination; a lot without a measured one passes.
    assert all(t.passed and t.completed - t.started == timedelta(days=14) for t in cleaning)
    grinding = [t for t in lot.test_history if t.after_stage is FlowStage.GRINDING]
    assert grinding, "the lot should reach grinding within August"
    assert grinding[0].started >= cleaning[0].started + timedelta(days=14)


def test_hold_days_is_a_parameter_per_step(greenfield_data: dict[str, Any]) -> None:
    data = no_supply(greenfield_data)
    data["current_round"] = 8
    data["lots"] = [raw_lot("LOT-A")]
    for hold in data["germination_holds"]:
        hold["hold_days"] = tagged(40)
    state, report = simulate_round(FactoryState.model_validate(data), seed=1)
    lot = lot_by_id(state, "LOT-A")
    assert lot.status is LotStatus.GERMINATION_HOLD and lot.stage is CLEANING
    assert lot.available_at.date() - lot.test_history[0].started == timedelta(days=40)
    assert report.lots_in_hold == 1


def test_full_buffer_blocks_the_step_before_it(populated_data: dict[str, Any]) -> None:
    # Round 9: the new cleaning line runs; legacy grinding pulls from BUF-CLEAN-OUT.
    data = no_supply(populated_data)
    out = next(b for b in data["buffers"] if b["id"] == "BUF-CLEAN-OUT")
    out["capacity_t"] = tagged(30)  # LOT-0002 (18 t) already waits in it
    data["lots"] += [raw_lot(f"LOT-R{i}", 20.0, "BUF-RAW") for i in range(6)]
    _, report = simulate_round(FactoryState.model_validate(data), seed=3)
    step = report.step(CLEANING)
    assert step.equipment == "new"
    assert step.blocked_hours > 7 * 24
    buffer = next(b for b in report.buffers if b.id == "BUF-CLEAN-OUT")
    assert buffer.max_level_t <= 30 + 1e-6
    assert report.blocking_hours >= step.blocked_hours


def test_missing_hold_buffer_is_reported(populated_data: dict[str, Any]) -> None:
    data = no_supply(populated_data)
    data["buffers"] = [b for b in data["buffers"] if b["id"] != "BUF-CLEAN-OUT"]
    data["lots"] = [raw_lot("LOT-R1", 20.0, "BUF-RAW")]
    _, report = simulate_round(FactoryState.model_validate(data), seed=3)
    assert any(e.kind == "no_buffer" and e.subject == CLEANING.value for e in report.events)
    assert report.step(CLEANING).blocked_hours > 0


def test_a_new_cleaning_line_takes_raw_seed_from_the_raw_intake(
    populated_data: dict[str, Any],
) -> None:
    """No raw buffer is needed: the raw intake feeds the first step on new lines too, and
    a raw buffer, when there is one, is filled first and costs storage."""
    data = copy.deepcopy(populated_data)
    data["buffers"] = [b for b in data["buffers"] if b["id"] != "BUF-RAW"]
    for lot in data["lots"]:
        if lot["location_id"] == "BUF-RAW":
            lot["location_id"] = None
    state, report = simulate_round(FactoryState.model_validate(data), seed=3)
    step = report.step(CLEANING)
    assert step.equipment == "new" and step.lots_processed > 0
    cleaned = [lot for lot in state.lots if lot.id.startswith("L09-") and lot.purchase_eur]
    assert cleaned, "September's arrivals should be cleaned on the new line"
    intake = next(b for b in report.buffers if b.id == "implicit:raw_receipt")
    assert not intake.designed and intake.capacity_t is None
    # With the raw buffer, the same month cleans as much, and the buffer costs storage.
    _, report_b = simulate_round(FactoryState.model_validate(populated_data), seed=3)
    assert report_b.step(CLEANING).tons_in == pytest.approx(step.tons_in, rel=0.25)
    raw_buffer = next(b for b in report_b.buffers if b.id == "BUF-RAW")
    assert raw_buffer.avg_level_t > 0
    storage = OpexCategory.STORAGE
    assert report_b.economics.opex_by_category[storage] > report.economics.opex_by_category[storage]


def test_direct_coupling_that_waits_is_not_a_missing_buffer(
    populated_data: dict[str, Any],
) -> None:
    """Without a hold after cleaning, its lots hand over one at a time to legacy grinding:
    cleaning waits (blocked hours), but no hold buffer is missing."""
    data = no_supply(populated_data)
    data["buffers"] = [b for b in data["buffers"] if b["id"] != "BUF-CLEAN-OUT"]
    data["germination_holds"] = [
        h for h in data["germination_holds"] if h["after_stage"] != CLEANING.value
    ]
    data["lots"] = [raw_lot(f"LOT-R{i}", 20.0, "BUF-RAW") for i in range(6)]
    _, report = simulate_round(FactoryState.model_validate(data), seed=3)
    assert not any(e.kind == "no_buffer" for e in report.events)
    assert report.step(CLEANING).blocked_hours > 0


def test_new_line_takes_over_at_removal_round(populated_data: dict[str, Any]) -> None:
    data = populated_data
    data["current_round"] = 8
    data["lots"] = [lot for lot in data["lots"] if lot["id"] == "LOT-0001"]
    move_cleaner_to_new_hall(data)
    data["machines"][0]["install_start_round"] = 7  # delivered 5, operational from 9
    step_data(data, "cleaning_calibration")["legacy"]["removal_round"] = 9
    state = FactoryState.model_validate(data)

    state_9, report_8 = simulate_round(state, seed=2)
    assert report_8.step(CLEANING).equipment == "legacy"
    assert report_8.step(CLEANING).lots_processed > 0
    assert state_9.machine_status(state_9.machines[0]) is MachineStatus.OPERATIONAL

    _, report_9 = simulate_round(state_9, seed=2)
    step = report_9.step(CLEANING)
    assert step.equipment == "new" and step.lines_running == 1
    assert step.lots_processed > 0


def test_only_flagged_lots_are_steeped(greenfield: FactoryState) -> None:
    final, _ = run(at_round(greenfield, 8), 3, seed=2)
    steeped = 0
    for lot in final.lots:
        stages = {t.after_stage for t in lot.test_history}
        if FlowStage.STEEPING in stages:
            assert lot.needs_steeping
            steeped += 1
    assert steeped > 0


def test_intake_cutoff_is_a_decision(greenfield_data: dict[str, Any]) -> None:
    data = no_supply(greenfield_data)
    data["current_round"] = 14  # February, the last month of campaign 1
    data["lots"] = [raw_lot(f"LOT-{i}") for i in range(5)]
    state = FactoryState.model_validate(data)
    _, default = simulate_round(state, seed=1)
    assert default.step(CLEANING).lots_processed == 0  # default cutoff: mid-January
    late = [{"action": "set_intake_cutoff", "campaign": 1, "days_before_end": 0}]
    _, report = simulate_round(state, late, seed=1)
    assert report.step(CLEANING).lots_processed == 5


def test_delayed_delivery_moves_installation(populated_data: dict[str, Any]) -> None:
    data = populated_data
    data["current_round"] = 5  # the cleaner is due for delivery this round
    data["lots"] = [lot for lot in data["lots"] if lot["id"] == "LOT-0001"]
    data["staff"] = [s for s in data["staff"] if s["hired_round"] <= 5]
    data["ledger"]["opex"] = []
    data["machines"][0]["install_start_round"] = 5
    data["sim_params"]["delivery_delay_probability"] = tagged(1)
    data["sim_params"]["delivery_delay_max_months"] = tagged(1)
    new_state, report = simulate_round(FactoryState.model_validate(data), seed=1)
    machine = new_state.machines[0]
    assert machine.delay_rounds == 1
    assert machine.install_start_round == 6
    assert {"delivery_delay", "install_moved"} <= {e.kind for e in report.events}


# ------------------------------------------------------------------ shifts


def test_shift_calendar(greenfield: FactoryState) -> None:
    p, start = greenfield.sim_params, greenfield.start_date

    def weekdays(year: int, month: int, days: int) -> int:
        return sum(1 for d in range(1, days + 1) if date(year, month, d).weekday() < 5)

    assert working_schedule(CLEANING, 8, start, p).total == 31 * 24  # 4 crews, 24/7
    assert working_schedule(CLEANING, 11, start, p).total == weekdays(2027, 11, 30) * 24
    assert working_schedule(CLEANING, 15, start, p).total == 0  # March: outside the campaign
    coating = working_schedule(FlowStage.COATING, 15, start, p)
    assert coating.total == weekdays(2028, 3, 31) * 16  # 2 x 8 h on weekdays
    assert [crews(CLEANING, r, p) for r in (8, 10, 11, 14, 15)] == [4, 4, 3, 3, 0]
    assert crews(FlowStage.COATING, 15, p) == 2


# ------------------------------------------------------------------ economics


def test_round_books_wages_and_opex(greenfield: FactoryState) -> None:
    new_state, report = simulate_round(greenfield, seed=1)
    economics = report.economics
    assert economics.capex_by_category == {
        CapexCategory.PROJECT_STAFF: pytest.approx(CORE_MONTHLY_EUR, abs=0.01)
    }
    assert new_state.ledger.capex_budget.remaining_eur == pytest.approx(
        30_000_000 - CORE_MONTHLY_EUR, abs=0.01
    )
    # January: legacy coating, packing and palletizing crews (2 crews x 5 operators).
    assert economics.opex_by_category[OpexCategory.OPERATIONS_STAFF] == pytest.approx(
        2 * 5 * OPERATOR_MONTHLY_EUR, abs=0.01
    )
    # Booking wages moves them from the reserve to the ledger; the commitment stays.
    assert new_state.committed_capex_eur() == pytest.approx(
        greenfield.committed_capex_eur(), abs=0.05
    )


def test_cost_per_unit_uses_pellet_tkw(greenfield: FactoryState) -> None:
    _, reports = run(at_round(greenfield, 8), 3, seed=1)
    sold = [r for r in reports if r.economics.tons_sold > 0]
    assert sold
    for r in sold:
        e = r.economics
        assert e.units_sold == pytest.approx(e.tons_sold * 10_000 / 40)
        assert e.cost_per_unit_eur == pytest.approx(
            (e.opex_eur + e.depreciation_eur) / e.units_sold
        )


# ------------------------------------------------------------------ Industry 4.5


def test_no_industry45_requirement_is_met_while_legacy_runs(greenfield: FactoryState) -> None:
    _, report = simulate_round(at_round(greenfield, 8), seed=1)
    assert report.industry45_met == 0
    assert len(report.industry45) == 7


def test_industry45_follows_machine_contributions(populated: FactoryState) -> None:
    machine, spec = populated.machines[0], populated.machine_catalog[0]
    runner = LineRunner(
        key="L-CLEAN-1",
        stage=CLEANING,
        line_id="L-CLEAN-1",
        legacy=False,
        rate=1.0,
        schedule=Schedule([(0.0, 100.0)]),
        process_machines=[(machine, spec)],
        machines=[(machine, spec)],
        rng=random.Random(0),
    )
    lines: dict[FlowStage, list[LineRunner]] = {s: [] for s in LINE_STAGES}
    lines[CLEANING] = [runner]
    equipment = {s: "none" for s in LINE_STAGES} | {CLEANING: "new"}
    month = MonthResult(
        round_=9,
        t0=datetime(2027, 9, 1),
        hours=720,
        campaign=1,
        equipment=equipment,
        lines=lines,
        nodes=[],
        events=[],
        raw_arrived_t=0,
        campaign_tons_raw=0,
        sold_t=0,
    )
    status = {s.requirement: s for s in evaluate(populated, month, CLEANING)}
    # The critical cleaner contributes machine_data and energy_per_ton.
    assert status[I45Requirement.MACHINE_DATA].met
    assert status[I45Requirement.ENERGY_PER_TON].met
    assert not status[I45Requirement.NO_MANUAL_ENTRY].met
    assert "cleaning_calibration" in status[I45Requirement.NO_MANUAL_ENTRY].reason
    assert not status[I45Requirement.PREDICTIVE_MAINTENANCE].met
    assert not status[I45Requirement.ERP_TO_LINE].met


# ------------------------------------------------------------------ Monte Carlo and CLI


def test_monte_carlo_summary(greenfield: FactoryState) -> None:
    summary = run_many(at_round(greenfield, 8), rounds=2, runs=3, seed=5)
    assert summary.runs == 3
    [campaign] = summary.campaigns
    stat = campaign.tons_raw
    assert campaign.campaign == 1 and stat.std >= 0
    assert stat.min <= stat.mean <= stat.max


def test_cli_prints_a_table_and_writes_json(tmp_path, capsys) -> None:
    decisions = tmp_path / "plan.yaml"
    decisions.write_text(
        "1:\n  - {action: schedule_removal, stage: grinding, removal_round: 15}\n"
        "2:\n  - {action: hire, staff_id: S-OP, role: operator}\n",
        encoding="utf-8",
    )
    out = tmp_path / "reports.json"
    args = ["run", str(GREENFIELD_PATH), "--rounds", "2", "--decisions", str(decisions)]
    assert main([*args, "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Bottleneck" in text and "Jan Y1" in text
    assert "round 2: rejected hire" in text
    reports = json.loads(out.read_text(encoding="utf-8"))
    assert [r["round"] for r in reports] == [1, 2]
    assert reports[0]["accepted_decisions"][0]["action"] == "schedule_removal"


def test_cli_saves_a_scripted_run_that_export_web_reads(tmp_path, capsys) -> None:
    decisions = tmp_path / "plan.yaml"
    decisions.write_text(
        "1:\n  - {action: schedule_removal, stage: grinding, removal_round: 15}\n",
        encoding="utf-8",
    )
    run_dir = tmp_path / "runs" / "scripted"
    args = ["run", str(GREENFIELD_PATH), "--rounds", "3", "--decisions", str(decisions)]
    assert main([*args, "--seed", "1", "--save-run", str(run_dir)]) == 0
    states = sorted(p.name for p in (run_dir / "state").iterdir())
    assert states == [f"after_round_{r:02d}.json" for r in (1, 2, 3)]
    rows = [
        json.loads(x) for x in (run_dir / "db" / "round_reports.jsonl").read_text().splitlines()
    ]
    assert [(r["run_id"], r["round"]) for r in rows] == [
        ("scripted", 1),
        ("scripted", 2),
        ("scripted", 3),
    ]
    assert rows[0]["report"]["accepted_decisions"][0]["action"] == "schedule_removal"
    records = (run_dir / "db" / "rounds.jsonl").read_text().splitlines()
    assert json.loads(records[0])["mode"] == "scripted"
    # The same plan and seed give the same states as a plain run.
    _, plain = run(
        FactoryState.load(GREENFIELD_PATH),
        3,
        1,
        {1: [{"action": "schedule_removal", "stage": "grinding", "removal_round": 15}]},
    )
    assert [r["report"]["campaign_tons_raw"] for r in rows] == [r.campaign_tons_raw for r in plain]
    out = tmp_path / "web"
    capsys.readouterr()
    assert (
        main(["export-web", "scripted", "--runs-dir", str(tmp_path / "runs"), "--out", str(out)])
        == 0
    )
    assert (out / "scripted" / "round_03.json").exists()
    assert (out / "scripted" / "registers.json").exists()
    printed = capsys.readouterr().out
    assert "a scripted run has no agent decisions" in printed
    assert "backfill-decision-log" not in printed  # only for the agents' older runs


def test_cli_monte_carlo(capsys) -> None:
    assert main(["run", str(GREENFIELD_PATH), "--rounds", "1", "--runs", "2"]) == 0
    assert "Monte Carlo: 2 runs" in capsys.readouterr().out


# ------------------------------------------------------------------ utilities (soft)


def test_machine_waits_for_utilities_and_is_reported(populated_data: dict[str, Any]) -> None:
    populated_data["utilities"]["units"][0]["capacity"] = tagged(40)  # cleaner needs 45 kW
    state = FactoryState.model_validate(no_supply(populated_data))
    _, report = simulate_round(state, seed=1)
    waiting = [e for e in report.events if e.kind == "waiting_for_utilities"]
    assert [e.subject for e in waiting] == ["M-CLEAN-1"]
    assert "power" in waiting[0].detail
    assert report.step(CLEANING).equipment == "none"

    unit = {
        "id": "U-POWER-2",
        "kind": "power",
        "description": "Extra transformer",
        "capacity": tagged(100),
        "price_eur": tagged(50_000),
        "lead_time_months": tagged(0),
        "commissioning_months": tagged(0),
        "useful_life_years": tagged(20),
    }
    decisions = [{"action": "order_utility_unit", "unit": unit}]
    new_state, report = simulate_round(state, decisions, seed=1)
    assert not [e for e in report.events if e.kind == "waiting_for_utilities"]
    assert report.step(CLEANING).equipment == "new"
    assert new_state.machine_status(new_state.machines[0], 9) is MachineStatus.OPERATIONAL


# ------------------------------------------------------------------ raw seed and stock


def test_unpelleted_seed_is_written_off_when_the_next_campaign_arrives(
    greenfield_data: dict[str, Any],
) -> None:
    data = greenfield_data
    data["current_round"] = 20  # August, year 2: campaign 2's raw seed starts to arrive
    retire_legacy(data)
    old = [
        raw_lot("OLD-RAW", 20.0),
        {
            **raw_lot("OLD-HOLD", 15.0),
            "tons": 11.475,
            "stage": "grinding",
            "status": "germination_hold",
            "available_at": "2028-08-05T00:00:00",
        },
        {
            **raw_lot("OLD-PELLETING", 10.0),
            "tons": 7.65,
            "stage": "pelleting",
            "status": "processing",
            "progress": 0.5,
        },
    ]
    data["lots"] = [*data["lots"], *old]
    state = FactoryState.model_validate(data)
    new_state, report = simulate_round(state, seed=1)

    for lot_id in ("OLD-RAW", "OLD-HOLD", "OLD-PELLETING"):
        assert lot_by_id(new_state, lot_id).status is LotStatus.WRITTEN_OFF
    assert report.raw_written_off_t == pytest.approx(45.0)
    # The raw seed was booked when it was bought; the loss books nothing more (no
    # materials before pelleting) and reports what the seed was bought for.
    assert report.economics.opex_by_category[OpexCategory.WRITE_OFF] == 0
    [write_off] = report.write_offs
    assert write_off.purchase_eur == pytest.approx(45 * state.sim_params.raw_price("GL-01"))
    assert any(e.kind == "raw_write_off" for e in report.events)
    # Pelleted stock is finished seed and is kept; this campaign's new seed arrives.
    assert lot_by_id(new_state, "STOCK-001").status is not LotStatus.WRITTEN_OFF
    assert report.raw_arrived_t == pytest.approx(0.30 * 6600, abs=0.1)


def test_lost_seed_counts_for_its_campaign_and_was_bought_in_its_year(
    greenfield_data: dict[str, Any],
) -> None:
    data = greenfield_data
    data["sim_params"]["raw_supply_t_by_campaign"] = {c: tagged(6600) for c in (1, 2, 3)}
    data["sim_params"]["min_sales_germination_pct"] = tagged(0)  # only the campaign loss
    final, reports = run(FactoryState.model_validate(data), 20, seed=1)
    by_round = {r.round: r for r in reports}
    lost_t = by_round[20].raw_written_off_t
    assert lost_t > 2000  # legacy cannot pellet 6,600 t
    c1, c2 = campaign_results(reports)
    process_loss = sum(
        w.raw_t for r in reports for w in r.write_offs if w.campaign == 1 and w.kind == "sorted_out"
    )
    assert process_loss > 0  # today's plant loses good seed in cleaning and grinding
    assert c1.raw_written_off_t == pytest.approx(lost_t + process_loss)
    # Every harvested ton of campaign 1 was bought in its own campaign: when it entered
    # processing, or at the end of the window (February) if it never did.
    own = [lot for lot in final.lots if lot.campaign == 1]
    assert sum(lot.intake_raw_t for lot in own) == pytest.approx(6600, abs=0.5)
    assert all(lot.purchase_eur is not None for lot in own)
    bought = sum(r.economics.opex_by_category[OpexCategory.RAW_MATERIAL] for r in reports)
    assert bought == pytest.approx(sum(lot.purchase_eur or 0 for lot in own), abs=1.0)
    assert all(
        by_round[r].economics.opex_by_category[OpexCategory.RAW_MATERIAL] == 0
        for r in (*range(1, 8), *range(15, 20))
    )
    assert any(e.kind == "raw_unprocessed" for e in by_round[14].events)
    # Losing it books nothing more, so campaign 1's opex is its own year's.
    assert by_round[20].economics.opex_by_category[OpexCategory.WRITE_OFF] == 0
    year_1 = sum(by_round[r].economics.opex_eur for r in range(8, 20))
    assert c1.opex_eur == pytest.approx(year_1)
    assert c2.opex_eur == pytest.approx(by_round[20].economics.opex_eur)


def test_opening_stock_keeps_coating_running_from_round_1(greenfield: FactoryState) -> None:
    _, reports = run(greenfield, 2, seed=1)
    for stage in (FlowStage.COATING, FlowStage.PACKING, FlowStage.PALLETIZING):
        assert reports[0].step(stage).equipment == "legacy"
    assert reports[0].step(FlowStage.COATING).lots_processed > 0
    assert reports[1].economics.tons_sold > 0


# ------------------------------------------------------------------ legacy removal deadline


def test_removal_after_round_19_is_rejected(greenfield: FactoryState) -> None:
    decisions = [
        {"action": "schedule_removal", "stage": "coating", "removal_round": 20},
        {"action": "schedule_removal", "stage": "packing", "removal_round": 19},
    ]
    new_state, report = simulate_round(greenfield, decisions)
    [rejected] = report.rejected_decisions
    assert rejected.index == 0
    assert "must be removed by round 19" in rejected.detail
    assert new_state.step(FlowStage.COATING).legacy.removal_round is None
    assert new_state.step(FlowStage.PACKING).legacy.removal_round == 19


def test_unscheduled_legacy_is_removed_in_round_19(greenfield: FactoryState) -> None:
    data = greenfield.model_dump()
    data["current_round"] = 19  # July, year 2
    data["process_steps"][0]["legacy"]["removal_round"] = 15  # cleaning: scheduled already
    start = FactoryState.model_validate(data)

    final, reports = run(start, 8, seed=1)  # rounds 19-26: campaign 2 without decisions
    forced = [e for e in reports[0].events if e.kind == "forced_legacy_removal"]
    assert sorted(e.subject for e in forced) == sorted(
        s.value for s in LOCKED_STAGES if s is not CLEANING
    )
    assert all(step.legacy.removal_round <= 19 for step in final.process_steps)
    for report in reports:
        assert all(step.equipment == "none" for step in report.steps)
    # Doing nothing costs the whole campaign: nothing is pelleted.
    assert sum(r.campaign_tons_raw for r in reports) == 0
    assert sum(r.raw_arrived_t for r in reports) == pytest.approx(6600, abs=0.5)


def test_unpelleted_seed_is_written_off_when_the_game_ends(greenfield: FactoryState) -> None:
    data = at_round(greenfield, 38).model_dump()  # February, year 4: the last round
    data["lots"] += [
        raw_lot("LATE-RAW", 20.0),
        {
            **raw_lot("LATE-PELLETING", 10.0),
            "tons": 7.65,
            "stage": "pelleting",
            "status": "processing",
            "progress": 0.5,
        },
    ]
    final, report = simulate_round(FactoryState.model_validate(data), seed=1)

    assert final.game_over
    for lot_id in ("LATE-RAW", "LATE-PELLETING"):
        assert lot_by_id(final, lot_id).status is LotStatus.WRITTEN_OFF
    assert lot_by_id(final, "STOCK-001").status is not LotStatus.WRITTEN_OFF  # pelleted
    [write_off] = report.write_offs
    assert (write_off.campaign, write_off.kind, write_off.lots) == (3, "end_of_game", 2)
    assert report.raw_written_off_t == pytest.approx(30.0)
    assert report.economics.opex_by_category[OpexCategory.WRITE_OFF] == 0  # bought already
    assert [e.kind for e in report.events if "write_off" in e.kind] == ["end_of_game_write_off"]

    [campaign_3] = campaign_results([report])
    assert campaign_3.campaign == 3
    assert campaign_3.raw_written_off_t == pytest.approx(30.0)
    assert campaign_3.opex_eur == pytest.approx(report.economics.opex_eur)


def test_consultant_is_hired_with_a_specialty(greenfield: FactoryState) -> None:
    hire = {
        "action": "hire",
        "staff_id": "S-CONS-PEL",
        "role": "consultant",
        "hours_per_month": 20,
        "specialty": "pelleting and drying equipment",
    }
    new_state, report = simulate_round(greenfield, [hire])
    consultant = next(s for s in new_state.staff if s.id == "S-CONS-PEL")
    assert consultant.specialty == "pelleting and drying equipment"
    assert "pelleting" in report.accepted_decisions[0].detail
