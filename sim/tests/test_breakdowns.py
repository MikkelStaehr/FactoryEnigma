"""Breakdowns and the line rate (SPEC.md#random-events, SPEC.md#machines): MTBF from the
spec or the step's default, and the rest of the OEE availability as a fixed factor."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import simulate_round
from ubs_sim.engine.flow import line_rate, mtbf_h, mttr_h, rest_availability
from ubs_sim.enums import FlowStage
from ubs_sim.models import MachineSpec

from .conftest import cleaner_spec, tagged

CLEANING = FlowStage.CLEANING_CALIBRATION


def _spec(**changes: Any) -> MachineSpec:
    data = cleaner_spec()  # capacity 4 t/h, OEE 0.90 / 0.95 / 0.98, no MTBF or MTTR
    data.update(changes)
    return MachineSpec.model_validate(data)


def test_mtbf_comes_from_the_spec_or_the_steps_default(greenfield: FactoryState) -> None:
    params = greenfield.sim_params
    plain = _spec()
    assert mtbf_h(plain, CLEANING, params) == 400
    assert mtbf_h(plain, FlowStage.PACKING, params) == 150  # the line's step decides
    assert mttr_h(plain, params) == 4
    own = _spec(mtbf_h=tagged(120), mttr_h=tagged(2))
    assert mtbf_h(own, CLEANING, params) == 120 and mttr_h(own, params) == 2
    # Every step that can have lines has a default, each an estimate with an interval.
    for stage, figure in params.default_mtbf_h_by_stage.items():
        assert stage.has_lines and figure.estimate and figure.interval, stage


def test_the_rest_of_the_availability_slows_the_line(greenfield: FactoryState) -> None:
    params = greenfield.sim_params
    spec = _spec()
    breakdowns = 400 / (400 + 4)  # MTBF / (MTBF + MTTR)
    assert rest_availability(spec, CLEANING, params) == pytest.approx(0.90 / breakdowns)
    # Breakdowns and the rest together keep the availability the spec gives.
    assert rest_availability(spec, CLEANING, params) * breakdowns == pytest.approx(0.90)
    assert line_rate(spec, CLEANING, params) == pytest.approx(4 * 0.95 * 0.98 * 0.90 / breakdowns)
    # Breakdowns alone can take more than the spec's availability: nothing more is lost.
    fragile = _spec(mtbf_h=tagged(20))
    assert rest_availability(fragile, CLEANING, params) == 1.0
    # Without OEE the default availability is the whole availability.
    bare = _spec(oee=None)
    assert rest_availability(bare, CLEANING, params) == pytest.approx(0.95 / breakdowns)


def test_stops_follow_running_hours_over_mtbf(populated_data: dict[str, Any]) -> None:
    """A new cleaning line busy all month stops about busy hours / MTBF times: one stop
    every 400 running hours, not one a day as when the whole availability loss was
    turned into breakdowns."""
    data = copy.deepcopy(populated_data)
    data["sim_params"]["raw_supply_t_by_campaign"] = {c: tagged(0) for c in (1, 2, 3)}
    data["lots"] = [
        {
            "id": f"LOT-R{i:02d}",
            "tons": 30.0,
            "raw_t": 30.0,
            "genetic_line": "GL-A",
            "origin": "FR",
            "status": "queued",
            "stage": "raw_receipt",
            "location_id": None,
        }
        for i in range(60)
    ]
    data["buffers"] = [b for b in data["buffers"] if b["id"] != "BUF-CLEAN-OUT"]
    data["buffers"].append(
        {
            "id": "BUF-CLEAN-OUT",
            "kind": "bin",
            "capacity_t": tagged(5000),
            "zone_id": "Z-PROD",
            "from_stage": "cleaning_calibration",
            "to_stage": "grinding",
        }
    )
    state = FactoryState.model_validate(data)
    stops = busy = down = 0.0
    for seed in range(20):
        _, report = simulate_round(state, seed=seed)
        step = report.step(CLEANING)
        stops += sum(1 for e in report.events if e.kind == "breakdown")
        busy += step.busy_hours
        down += step.down_hours
    assert busy > 20 * 400  # the line was busy most of each month
    assert stops == pytest.approx(busy / 400, rel=0.35)
    assert down / (busy + down) < 0.03  # was about 10 % with MTBF = MTTR x A / (1 - A)
