"""Every number is tagged as source or estimate (SPEC.md#data-provenance)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from ubs_sim import RULES, FactoryState, Figure
from ubs_sim.figure import iter_provenance
from ubs_sim.models import LegacyLine

from .conftest import GREENFIELD_PATH, SPEC_PATH

# Simulation state: derived from tagged inputs, so not tagged itself.
# Keep in sync with the list in SPEC.md#data-provenance.
STATE_KEYS = {
    "schema_version",
    "current_round",
    "hired_round",
    "left_round",
    "ordered_round",
    "install_start_round",
    "delay_rounds",
    "raw_t",
    "intake_raw_t",
    "purchase_eur",
    "progress",
    "campaign",
    "days_before_end",
    "removal_round",
    "round",
    "in_service_round",
    "tons",
    "germination_pct",
    "waste_share",
    "materials_eur",
    "hours_per_month",
    "amount_eur",
    "hourly_rate_dkk",
}


def untagged_numbers(node: Any, path: str = "") -> Iterator[str]:
    """Paths of numbers that are neither a Figure value nor simulation state."""
    if isinstance(node, dict):
        is_figure = "value" in node and ("source" in node or "estimate" in node)
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            if isinstance(value, bool) or (is_figure and key == "interval"):
                continue  # an estimate's interval belongs to its Figure
            if isinstance(value, int | float):
                if not ((key == "value" and is_figure) or key in STATE_KEYS):
                    yield child
            else:
                yield from untagged_numbers(value, child)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            if isinstance(item, int | float) and not isinstance(item, bool):
                yield f"{path}[{i}]"
            else:
                yield from untagged_numbers(item, f"{path}[{i}]")


def github_anchor(heading: str) -> str:
    slug = heading.strip().lower()
    slug = re.sub(r"[^a-z0-9 \-]", "", slug)
    return slug.replace(" ", "-")


def spec_anchors() -> set[str]:
    text = SPEC_PATH.read_text(encoding="utf-8")
    return {github_anchor(m) for m in re.findall(r"^#{1,6}\s+(.+)$", text, flags=re.M)}


# ------------------------------------------------------------------ Figure rules


@pytest.mark.parametrize(
    "data",
    [
        {"value": 1},  # neither
        {"value": 1, "source": "https://example.com", "estimate": "both"},  # both
        {"value": 1, "source": "example.com/no-scheme"},
        {"value": 1, "source": "SPEC.md"},  # missing anchor
        {"value": 1, "estimate": "   "},
        {"value": True, "estimate": "booleans are not numbers"},
        {"value": float("nan"), "estimate": "not finite"},
        {"value": 1, "estimate": "x", "unit": "kg"},  # unknown field
        {"value": 1, "source": "https://example.com", "confidence": "high"},
        {"value": 1, "source": "https://example.com", "interval": [0, 2]},
        {"value": 1, "estimate": "x", "confidence": "certain"},
        {"value": 5, "estimate": "x", "interval": [1, 4]},  # value outside
        {"value": 1, "estimate": "x", "interval": [0, 1, 2]},
    ],
)
def test_invalid_figures_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Figure.model_validate(data)


@pytest.mark.parametrize(
    "data",
    [
        {"value": 2.5, "source": "https://www.example.com/datasheet.pdf"},
        {"value": 2, "source": "SPEC.md#lines-and-coupling"},
        {"value": 0.85, "estimate": "Typical OEE for a well-run seed line"},
        {
            "value": 900_000,
            "estimate": "Comparable cleaning lines, order of magnitude EUR 1M",
            "confidence": "low",
            "interval": [600_000, 1_300_000],
        },
    ],
)
def test_valid_figures(data: dict[str, Any]) -> None:
    assert Figure.model_validate(data).value == data["value"]


def test_figure_serialises_compactly() -> None:
    figure = Figure(value=3300, estimate="Rationale")
    assert figure.model_dump(mode="json") == {"value": 3300, "estimate": "Rationale"}
    assert list(figure.model_dump()) == ["value", "estimate"]
    assert isinstance(Figure.model_validate({"value": 3300, "estimate": "r"}).value, int)
    full = Figure(value=2, estimate="r", confidence="medium", interval=[1, 3])
    assert list(full.model_dump(mode="json")) == ["value", "estimate", "confidence", "interval"]


def test_todo_marker() -> None:
    assert Figure(value=1, estimate="TODO: measure").is_todo
    assert not Figure(value=1, estimate="Measured last year").is_todo
    assert not Figure(value=1, source="https://example.com").is_todo


def test_legacy_numbers_must_be_estimates() -> None:
    with pytest.raises(ValidationError, match="legacy equipment numbers must be estimates"):
        LegacyLine(
            zone_id="Z-PROD",
            capacity_t_per_campaign=Figure(value=3300, source="SPEC.md#campaign"),
            operators_per_shift=Figure(value=2, estimate="placeholder"),
        )


# ------------------------------------------------------------------ whole-model checks


def test_every_number_in_the_greenfield_yaml_is_tagged() -> None:
    raw = yaml.safe_load(GREENFIELD_PATH.read_text(encoding="utf-8"))
    assert list(untagged_numbers(raw)) == []


def test_every_number_in_a_populated_state_is_tagged(populated: FactoryState) -> None:
    # Guards the models themselves: no numeric field may bypass Figure.
    assert list(untagged_numbers(populated.model_dump(mode="json"))) == []


def test_rules_are_sourced_from_the_spec() -> None:
    for path, provenance in iter_provenance(RULES):
        assert provenance.source is not None, path
        assert provenance.source.startswith("SPEC.md#"), path


def test_spec_anchors_resolve(greenfield: FactoryState) -> None:
    anchors = spec_anchors()
    referenced = {
        p.source.removeprefix("SPEC.md#")
        for obj in (RULES, greenfield)
        for _, p in iter_provenance(obj)
        if p.source is not None and p.source.startswith("SPEC.md#")
    }
    assert referenced, "expected SPEC.md references"
    assert referenced <= anchors, f"unknown SPEC.md anchors: {sorted(referenced - anchors)}"


def test_spec_references_in_code_and_data_resolve() -> None:
    """Every ``SPEC.md#anchor`` mentioned in the code or scenario files exists."""
    root = SPEC_PATH.parent
    files = [*(root / "sim" / "src").rglob("*.py"), *(root / "data").glob("*.yaml")]
    referenced = {
        anchor
        for path in files
        for anchor in re.findall(r"SPEC\.md#([a-z0-9-]+)", path.read_text(encoding="utf-8"))
    }
    assert referenced, "expected SPEC.md references in the code"
    missing = sorted(referenced - spec_anchors())
    assert not missing, f"unknown SPEC.md anchors: {missing}"
