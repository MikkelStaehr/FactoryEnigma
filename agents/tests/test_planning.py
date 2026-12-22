"""Planning checks in the briefing (facts only, like the order deadlines): holds without a
buffer, equipment without supply, Industry 4.5 covered in part."""

from __future__ import annotations

import copy
from typing import Any

import yaml

from ubs_agents.briefing import briefing
from ubs_agents.llm.mock import CLEANER_SPEC
from ubs_agents.planning import holds_text, industry45_text, planning_text, supply_text
from ubs_agents.schemas import Notebook
from ubs_sim import FactoryState
from ubs_sim.engine.decisions import apply_decisions

from .conftest import SCENARIO


def _spec(spec_id: str, stage: str | None, **changes: Any) -> dict[str, Any]:
    spec = copy.deepcopy(CLEANER_SPEC)  # 45 kW, lead 4 months, critical, machine_data
    spec.update(id=spec_id, model=spec_id, stage=stage, **changes)
    return spec


def _state(round_: int = 13) -> FactoryState:
    """Round 13: coating (legacy stops r19) and cleaning (legacy stops r15) each have a
    new line with an ordered machine in Z-WH."""
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["current_round"] = round_
    for step in data["process_steps"]:
        removal = {"coating": 19, "packing": 19, "palletizing": 19}.get(step["stage"], 15)
        step["legacy"]["removal_round"] = removal
    state = FactoryState.model_validate(data)
    decisions = [
        {"action": "add_machine_spec", "spec": _spec("SPEC-COAT", "coating")},
        {"action": "add_machine_spec", "spec": _spec("SPEC-CLN", "cleaning_calibration")},
        {"action": "add_line", "stage": "coating", "line": {"id": "L-COAT-1"}},
        {"action": "add_line", "stage": "cleaning_calibration", "line": {"id": "L-CLN-1"}},
        {"action": "add_line", "stage": "cleaning_calibration", "line": {"id": "L-CLN-2"}},
        {
            "action": "order_machine",
            "machine_id": "M-COAT-1",
            "spec_id": "SPEC-COAT",
            "zone_id": "Z-WH",
            "line_id": "L-COAT-1",
            "install_start_round": 17,  # delivered r17, ready r19 when legacy coating stops
        },
        {
            "action": "order_machine",
            "machine_id": "M-CLN-1",
            "spec_id": "SPEC-CLN",
            "zone_id": "Z-WH",
            "line_id": "L-CLN-1",
        },
    ]
    new, _, rejected = apply_decisions(state, decisions)
    assert not rejected, rejected
    return new


def _buffer(buffer_id: str, from_stage: str, lead: float) -> dict[str, Any]:
    return {
        "action": "add_buffer",
        "buffer": {
            "id": buffer_id,
            "kind": "bin",
            "capacity_t": {"value": 300, "estimate": "test"},
            "zone_id": "Z-WH",
            "from_stage": from_stage,
            "price_eur": {"value": 90_000, "estimate": "test"},
            "lead_time_months": {"value": lead, "estimate": "test"},
            "useful_life_years": {"value": 25, "estimate": "test"},
        },
    }


def test_a_tested_step_without_a_hold_buffer_is_listed_with_its_deadline() -> None:
    state = _state()
    [coating, cleaning] = sorted(holds_text(state), key=lambda line: "cleaning" in line)
    assert coating.startswith(
        "- coating (germination hold 14 days after it): runs on new equipment from r19 "
        "(M-COAT-1 ready r19). Buffers for the hold: none ordered. Needed by r19."
    )
    assert "lead 3 months: order by r16 (slack 3 round(s))" in coating
    assert cleaning.startswith("- cleaning_calibration (germination hold 14 days after it)")
    # A buffer from coating that is ready in time: coating drops out of the list.
    with_buffer, _, rejected = apply_decisions(state, [_buffer("BUF-COAT", "coating", 3)])
    assert not rejected
    lines = holds_text(with_buffer)
    assert not any(line.startswith("- coating") for line in lines)
    # The plant's own buffer lead times are the ones shown now.
    assert "A buffer ordered with lead 3 months: order by" in lines[0]


def test_equipment_that_starts_without_supply_is_listed() -> None:
    [power, *_] = [line for line in supply_text(_state()) if line.startswith("- power")]
    assert power.startswith(
        "- power: ordered equipment that starts without it: M-CLN-1 (r19), M-COAT-1 (r19)."
    )
    assert "Short by 90 kW at r19. Needed by r19." in power
    assert "lead 3 months: order by r14 (slack 1 round(s))" in power


def test_industry45_covered_in_part_names_the_steps_and_lines() -> None:
    state = _state()
    text = "\n".join(industry45_text(state, [2, 3]))
    # The cleaner meters energy itself, so both ordered steps cover energy_per_ton.
    assert "energy_per_ton" not in text
    assert (
        "- inline_quality (per step): not covered. Not covered on: cleaning_calibration "
        "(L-CLN-1, L-CLN-2); coating (L-COAT-1). Needed by r19, r20. No spec in the "
        "catalog adds inline_quality: lead time unknown." in text
    )
    sensor = _spec("SPEC-NIR", None, category="inline_sensor", industry45=["inline_quality"])
    sensor.pop("capacity_t_per_h")
    decisions = [
        {"action": "add_machine_spec", "spec": sensor},
        {
            "action": "order_machine",
            "machine_id": "M-NIR-1",
            "spec_id": "SPEC-NIR",
            "zone_id": "Z-WH",
            "line_id": "L-CLN-1",
        },
    ]
    state, _, rejected = apply_decisions(state, decisions)
    assert not rejected
    text = "\n".join(industry45_text(state, [2, 3]))
    assert (
        "- inline_quality (per step): partly (1 of 2 steps). Not covered on: coating "
        "(L-COAT-1). Needed by r19." in text
    )
    assert "Spec SPEC-NIR (lead 4 + commissioning 2 months): for r19: order by r13" in text
    assert (
        "- predictive_maintenance (process machines, by spec or a kit that monitors them)" in text
    )
    assert "- erp_to_line (the whole plant): no ordered machine or system" in text


def test_the_checks_are_facts_in_the_briefing() -> None:
    state = _state()
    text = planning_text(state)
    assert text.startswith("## Planning checks (computed from the state: facts, not advice)")
    for word in ("should", "recommend", "must order", "we suggest"):
        assert word not in text.lower()
    assert "## Planning checks" in briefing(state, None, Notebook())
    # Nothing to check before any new equipment is ordered, and none after the last
    # campaign has started.
    assert planning_text(FactoryState.load(SCENARIO)) == ""
