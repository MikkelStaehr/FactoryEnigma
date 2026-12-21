"""registers.json: the orders, the staff and the research catalog of an exported run."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import simulate_round
from ubs_sim.enums import CostCenter
from ubs_sim.export_registers import catalog, operators, orders, staff, ubs_price_answers
from ubs_sim.export_web import derive, export_run
from ubs_sim.rules import RULES

from .conftest import move_cleaner_to_new_hall, tagged
from .test_export_web import ROUNDS, RUN_ID, _write_run


def _state(populated_data: dict[str, Any]) -> FactoryState:
    """Round 9 of the populated plant, plus a new hall (ordered in round 1, ready in
    round 3), a buffer ordered in round 8 and an overrun on the cleaner."""
    data = copy.deepcopy(populated_data)
    move_cleaner_to_new_hall(data)
    data["machine_catalog"][0]["price_eur"] = {
        "value": 850_000,
        "estimate": "catalog",
        "confidence": "medium",
        "interval": [700_000, 1_000_000],
    }
    data["buffers"].append(
        {
            "id": "BUF-PEL",
            "name": "Pellet bin",
            "kind": "bin",
            "capacity_t": tagged(80),
            "zone_id": "Z-NEW",
            "from_stage": "pelleting",
            "to_stage": "coating",
            "price_eur": tagged(60_000),
            "lead_time_months": tagged(3),
            "useful_life_years": tagged(20),
            "ordered_round": 8,
        }
    )
    data["ledger"]["capex_budget"]["entries"].append(
        {
            "round": 5,
            "category": "machines",
            "amount_eur": 85_000,
            "description": "price overrun: machine M-CLEAN-1 (Test Cleaner 2000)",
            "ref_id": "M-CLEAN-1",
        }
    )
    return FactoryState.model_validate(data)


def _derived(state: FactoryState) -> dict[str, Any]:
    _, report = simulate_round(state, [], seed=1)
    return derive(state, report, 9)


def test_orders_have_their_dates_status_and_final_price(populated_data: dict[str, Any]) -> None:
    state = _state(populated_data)
    rows = {o["id"]: o for o in orders(state, _derived(state), 9)}
    assert set(rows) == {"M-CLEAN-1", "U-POWER-1", "U-AIR-1", "U-EXT-1", "BUF-PEL", "B-NEW"}
    assert "BUF-RAW" not in rows  # stands from the start: not an order

    cleaner = rows["M-CLEAN-1"]
    assert (cleaner["kind"], cleaner["supplier"], cleaner["model"]) == (
        "machine",
        "Example GmbH",
        "Test Cleaner 2000",
    )
    assert (cleaner["stage"], cleaner["line_id"], cleaner["zone_id"]) == (
        "cleaning_calibration",
        "L-CLEAN-1",
        "Z-NEW",
    )
    assert (cleaner["ordered_round"], cleaner["delivery_round"], cleaner["ready_round"]) == (
        1,
        5,
        7,
    )
    assert cleaner["status"] == "operational" and cleaner["confidence"] == "medium"
    assert cleaner["price"]["interval"] == [700_000, 1_000_000]
    assert cleaner["price_final"] and cleaner["final_round"] == 5
    assert (cleaner["overrun_eur"], cleaner["overrun_round"]) == (85_000, 5)
    assert cleaner["overrun_share"] == 0.1 and cleaner["final_price_eur"] == 935_000

    power = rows["U-POWER-1"]
    assert power["kind"] == "utility" and power["what"] == "Test power unit"
    assert power["status"] == "operational" and power["price_final"]
    assert power["confidence"] == "low"  # an estimate without one counts as low
    assert power["overrun_eur"] == 0 and power["final_price_eur"] == 400_000

    bin_ = rows["BUF-PEL"]  # ordered in round 8, ready in round 11
    assert (bin_["kind"], bin_["what"], bin_["status"]) == ("buffer", "Pellet bin", "on_order")
    assert bin_["ready_round"] == 11 and not bin_["price_final"]
    assert bin_["final_price_eur"] is None

    hall = rows["B-NEW"]
    assert (hall["kind"], hall["status"], hall["ready_round"]) == ("building", "ready", 3)
    assert hall["final_price_eur"] == 2_000_000


def test_staff_cost_per_month_to_date_and_cost_centre(populated_data: dict[str, Any]) -> None:
    state = FactoryState.model_validate(populated_data)
    rows = {s["id"]: s for s in staff(state, 9)}
    consultant = rows["S-CONS-1"]
    month = 2000 * 40 / RULES.dkk_per_eur.value
    assert consultant["hours_per_month"] == 40 and consultant["booked_as"] == "capex"
    assert consultant["monthly_cost_eur"] == pytest.approx(month, abs=0.01)
    assert consultant["cost_to_date_eur"] == pytest.approx(8 * month, abs=0.01)  # rounds 2-9
    operator = rows["S-OP-1"]
    assert operator["booked_as"] == "opex" and operator["cost_center"] == "operations"
    pm = rows["S-PM"]
    assert pm["hired_round"] == 1 and pm["employed"] and pm["left_round"] is None


def test_operators_are_the_operations_wages_less_the_named_roles(
    populated_data: dict[str, Any],
) -> None:
    data = copy.deepcopy(populated_data)
    data["staff"] = [s for s in data["staff"] if s["id"] != "S-OP-1"]
    data["ledger"]["opex"] = [
        {"round": 8, "category": "operations_staff", "amount_eur": 30_000, "description": "x"},
        {"round": 9, "category": "operations_staff", "amount_eur": 45_000, "description": "x"},
    ]
    state = FactoryState.model_validate(data)
    named = state.staff_cost_eur(9, CostCenter.OPERATIONS)
    result = operators(state, [7, 8, 9])
    assert [r["eur"] for r in result["by_round"]] == [0, 30_000, round(45_000 - named, 2)]
    assert result["last_eur"] == result["by_round"][-1]["eur"]
    assert result["total_eur"] == pytest.approx(30_000 + 45_000 - named, abs=0.01)


# ---------------------------------------------------------------------- the catalog

PAGE = """supplier: Example GmbH
products:
- model: EX-1
  kind: Pelleting pan
  stages: [pelleting]
  figures:
  - {name: capacity, value: 1.5, unit: t/h, note: ''}
notes: Industrial scale.
id: example-ex-1
url: https://example.com/ex-1.pdf
title: EX-1 datasheet
fetched: '2026-12-20'
run_id: run-a
round: 4
agent_id: S-PE
pdf: true
"""

PRICES = """whole_plant_benchmarks:
- id: kws_einbeck
  name: KWS Einbeck
  value: 51000000.0
  unit: EUR in total
  period: 2019-2022
  covers: expansion
  note: not greenfield
  sources:
  - {url: 'https://example.com/kws', gives: press release}
categories:
- id: pelleting
  name: Pelleting incl. drying
  researched: '2026-12-20'
  searched: one search
  items:
  - item: Pelleting line
    unit: EUR per line
    value: 3500000.0
    interval: [2000000.0, 5000000.0]
    confidence: low
    basis: estimate
    sources:
    - {url: 'https://example.com/pel', gives: context}
- id: coating
  name: Coating
  items: []
"""

QUESTIONS = """# Spørgsmål til UBS

## Åbne

### Q-010: Hvad kostede jeres coatinganlæg?

- Teamets estimat imens: 180.000 EUR
- Påvirker: ingen
- Svar fra UBS:

## Besvaret

### Q-001: Hvad er råvarens værdi pr. ton?

- Svar fra UBS: 1.000.000 DKK/t.

### Q-031: Hvad kostede jeres pilleringslinje sidst?

- Påvirker: pris pr. linje
- Svar fra UBS: 4,2 mio. EUR i 2019,
  inkl. tørring.

### Q-032: Kører testene parallelt?

- Svar fra UBS: Ja.
"""


def _catalog_dir(tmp_path: Path) -> tuple[Path, Path, Path]:
    pages = tmp_path / "catalog"
    pages.mkdir()
    (pages / "example-ex-1.yaml").write_text(PAGE, encoding="utf-8")
    (pages / "prices.yaml").write_text(PRICES, encoding="utf-8")
    (pages / "README.md").write_text("# not a page\n", encoding="utf-8")
    questions = tmp_path / "questions.md"
    questions.write_text(QUESTIONS, encoding="utf-8")
    return pages, pages / "prices.yaml", questions


def test_catalog_pages_prices_and_ubs_answers(tmp_path: Path) -> None:
    pages, prices, questions = _catalog_dir(tmp_path)
    data = catalog(pages, prices, questions)
    [page] = data["pages"]
    assert (page["supplier"], page["url"], page["run_id"], page["round"]) == (
        "Example GmbH",
        "https://example.com/ex-1.pdf",
        "run-a",
        4,
    )
    assert page["products"][0]["stages"] == ["pelleting"] and page["pdf"]
    pel, coat = data["price_categories"]
    assert pel["items"][0]["interval"] == [2_000_000, 5_000_000]
    assert pel["ubs_answers"] == ["Q-031"] and coat["ubs_answers"] == []
    assert data["benchmarks"][0]["name"] == "KWS Einbeck"
    # Answered questions on prices only: not the open coating question, not Q-001 (a
    # value, no price word) and not Q-032
    answers = {q["id"]: q for q in data["ubs_price_answers"]}
    assert set(answers) == {"Q-031"}
    assert answers["Q-031"]["answer"] == "4,2 mio. EUR i 2019, inkl. tørring."


def test_ubs_price_answers_of_a_missing_file_are_none(tmp_path: Path) -> None:
    assert ubs_price_answers(tmp_path / "nope.md") == []


def test_the_export_writes_registers_from_the_runs_own_catalog(
    tmp_path: Path, populated_data: dict[str, Any]
) -> None:
    _write_run(tmp_path / "runs", populated_data)
    shared, _, questions = _catalog_dir(tmp_path)
    own = tmp_path / "runs" / RUN_ID / "research_catalog"
    own.mkdir()
    (own / "mine.yaml").write_text(PAGE.replace("example-ex-1", "mine"), encoding="utf-8")
    summary = export_run(tmp_path / "runs" / RUN_ID, tmp_path / "web", shared, questions)
    assert summary.registers["catalog pages"] == 1
    data = json.loads((tmp_path / "web" / RUN_ID / "registers.json").read_text(encoding="utf-8"))
    assert data["round"] == ROUNDS and data["capex_budget_eur"] > 0
    assert [p["id"] for p in data["catalog"]["pages"]] == ["mine"]
    assert data["catalog"]["pages_dir"] == f"{RUN_ID}/research_catalog"
    # The run has no prices.yaml of its own: the shared one
    assert [c["id"] for c in data["catalog"]["price_categories"]] == ["pelleting", "coating"]
    assert {o["id"] for o in data["orders"]} >= {"M-CLEAN-1", "U-POWER-1"}
    assert [s["id"] for s in data["staff"]][:1] == ["S-PM"]
    assert [r["round"] for r in data["operators"]["by_round"]] == list(range(1, ROUNDS + 1))
