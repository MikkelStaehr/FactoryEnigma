"""Shared fixtures: the greenfield scenario and a populated variant of it."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from ubs_sim import FactoryState

REPO_ROOT = Path(__file__).resolve().parents[2]
GREENFIELD_PATH = REPO_ROOT / "data" / "greenfield_start.yaml"
SPEC_PATH = REPO_ROOT / "SPEC.md"


def tagged(value: float, rationale: str = "Test fixture value") -> dict[str, Any]:
    """A Figure as raw data, tagged as an estimate."""
    return {"value": value, "estimate": rationale}


def step_data(data: dict[str, Any], stage: str) -> dict[str, Any]:
    return next(s for s in data["process_steps"] if s["stage"] == stage)


def cleaner_spec(**overrides: Any) -> dict[str, Any]:
    spec = {
        "id": "SPEC-CLEANER",
        "model": "Test Cleaner 2000",
        "manufacturer": "Example GmbH",
        "category": "process",
        "stage": "cleaning_calibration",
        "capacity_t_per_h": tagged(4.0),
        "power_kw": tagged(45),
        "compressed_air_nm3_per_h": tagged(30),
        "extraction_m3_per_h": tagged(2000),
        "atex_rating": "zone_22",
        "width_m": tagged(3.0),
        "depth_m": tagged(6.0),
        "height_m": tagged(4.5),
        "price_eur": tagged(850_000),
        "lead_time_months": tagged(4),
        "maintenance_eur_per_year": tagged(25_000),
        "useful_life_years": tagged(15),
        "oee": {
            "availability": tagged(0.9),
            "performance": tagged(0.95),
            "quality": tagged(0.98),
        },
        "critical": True,
        "industry45": ["machine_data", "energy_per_ton"],
    }
    spec.update(overrides)
    return spec


def utility_unit(unit_id: str, kind: str, capacity: float, price: float) -> dict[str, Any]:
    return {
        "id": unit_id,
        "kind": kind,
        "description": f"Test {kind} unit",
        "capacity": tagged(capacity),
        "price_eur": tagged(price),
        "lead_time_months": tagged(1),
        "useful_life_years": tagged(20),
        "ordered_round": 1,
    }


def move_cleaner_to_new_hall(data: dict[str, Any]) -> None:
    """Place the cleaner in a new building, away from the legacy cleaning line."""
    data["site"]["buildings"].append(
        {
            "id": "B-NEW",
            "name": "New process hall",
            "existing": False,
            "width_m": tagged(40),
            "depth_m": tagged(30),
            "ceiling_height_m": tagged(12),
            "price_eur": tagged(2_000_000),
            "construction_months": tagged(2),
            "useful_life_years": tagged(30),
            "ordered_round": 1,  # ready in round 3, before the cleaner is installed
        }
    )
    data["site"]["zones"].append(
        {
            "id": "Z-NEW",
            "name": "New process hall",
            "kind": "production",
            "building_id": "B-NEW",
            "area_m2": tagged(1200),
        }
    )
    data["machines"][0]["zone_id"] = "Z-NEW"


@pytest.fixture
def greenfield_data() -> dict[str, Any]:
    """The raw greenfield scenario as loaded from YAML (free to mutate)."""
    return yaml.safe_load(GREENFIELD_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def greenfield() -> FactoryState:
    return FactoryState.load(GREENFIELD_PATH)


@pytest.fixture
def populated_data(greenfield_data: dict[str, Any]) -> dict[str, Any]:
    """Greenfield in round 9 with one new cleaning line running and some state.

    Timeline: the cleaner is ordered in round 1 with 4 months lead time + 2 months
    commissioning, so it is delivered (installation starts) in round 5 and is
    operational from round 7. It stands in Z-PROD, the same zone as the legacy
    cleaning line, which is removed in round 4.
    """
    data = copy.deepcopy(greenfield_data)
    data["current_round"] = 9

    cleaning = step_data(data, "cleaning_calibration")
    cleaning["legacy"]["removal_round"] = 4
    cleaning["lines"] = [{"id": "L-CLEAN-1", "name": "Cleaning line 1"}]

    data["machine_catalog"] = [cleaner_spec()]
    data["machines"] = [
        {
            "id": "M-CLEAN-1",
            "spec_id": "SPEC-CLEANER",
            "zone_id": "Z-PROD",
            "line_id": "L-CLEAN-1",
            "ordered_round": 1,
        }
    ]
    data["utilities"]["units"] = [
        utility_unit("U-POWER-1", "power", 500, 400_000),
        utility_unit("U-AIR-1", "compressed_air", 100, 120_000),
        utility_unit("U-EXT-1", "extraction", 5000, 300_000),
    ]
    data["buffers"] = [
        {
            "id": "BUF-RAW",
            "kind": "warehouse",
            "capacity_t": tagged(500),
            "zone_id": "Z-WH",
            "from_stage": "raw_receipt",
            "to_stage": "cleaning_calibration",
        },
        {
            "id": "BUF-CLEAN-OUT",
            "kind": "bin",
            "capacity_t": tagged(150),
            "zone_id": "Z-PROD",
            "from_stage": "cleaning_calibration",
            "to_stage": "grinding",
        },
    ]
    data["lots"] = [
        {
            "id": "LOT-0001",
            "tons": 24.5,
            "raw_t": 24.5,
            "genetic_line": "GL-A",
            "origin": "FR",
            "status": "queued",
            "stage": "raw_receipt",
            "location_id": "BUF-RAW",
        },
        {
            "id": "LOT-0002",
            "tons": 18.0,
            "raw_t": 18.0,
            "genetic_line": "GL-B",
            "origin": "IT",
            "status": "germination_hold",
            "stage": "cleaning_calibration",
            "location_id": "BUF-CLEAN-OUT",
            "needs_steeping": False,
            "available_at": "2027-09-15T00:00:00",
            "test_history": [
                {
                    "test_name": "germination_7d_a",
                    "after_stage": "cleaning_calibration",
                    "started": "2027-09-01",
                    "completed": "2027-09-08",
                    "germination_pct": 92.5,
                    "passed": True,
                },
                {
                    "test_name": "germination_14d_a",
                    "after_stage": "cleaning_calibration",
                    "started": "2027-09-01",
                },
            ],
        },
    ]
    data["staff"] += [
        {
            "id": "S-CONS-1",
            "role": "consultant",
            "wage_class": "consultant",
            "hourly_rate_dkk": 2000,
            "hired_round": 2,
            "hours_per_month": 40,
        },
        {
            "id": "S-OP-1",
            "role": "operator",
            "wage_class": "blue_collar",
            "hourly_rate_dkk": 240,
            "hired_round": 6,
        },
    ]
    data["ledger"]["capex_budget"]["entries"] = [
        {
            "round": 1,
            "category": "machines",
            "amount_eur": 850_000,
            "description": "Cleaner M-CLEAN-1",
            "ref_id": "M-CLEAN-1",
            "useful_life_years": tagged(15),
            "in_service_round": 7,
        },
        *(
            {
                "round": 1,
                "category": "utilities",
                "amount_eur": amount,
                "description": f"Utility unit {unit_id}",
                "ref_id": unit_id,
                "useful_life_years": tagged(20),
                "in_service_round": 4,
            }
            for unit_id, amount in (
                ("U-POWER-1", 400_000),
                ("U-AIR-1", 120_000),
                ("U-EXT-1", 300_000),
            )
        ),
        {
            "round": 2,
            "category": "consultants",
            "amount_eur": 10_723.86,
            "description": "Consultant S-CONS-1, 40 h",
            "ref_id": "S-CONS-1",
        },
    ]
    data["ledger"]["opex"] = [
        {
            "round": 8,
            "category": "operations_staff",
            "amount_eur": 5_158.18,
            "description": "Operator S-OP-1",
            "ref_id": "S-OP-1",
        }
    ]
    return data


@pytest.fixture
def populated(populated_data: dict[str, Any]) -> FactoryState:
    return FactoryState.model_validate(populated_data)
