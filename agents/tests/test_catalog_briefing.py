"""Which research catalog entries the briefing shows within its cap: steps take turns in
order of priority (bottleneck or no slack, no equipment ordered, the rest); within a step,
industrial scale and datasheets first."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import CLEANER_SPEC
from ubs_agents.research_catalog import (
    CatalogEntry,
    ResearchCatalog,
    briefing_selection,
    briefing_text,
    small_scale,
    urgent_steps,
)
from ubs_sim import FactoryState
from ubs_sim.engine import apply_decisions
from ubs_sim.enums import FlowStage

from .conftest import REPO_ROOT, SCENARIO

CATALOG = REPO_ROOT / "data" / "research_catalog"
CAP = AgentConfig.load().limits.catalog_briefing_entries


def _spec(spec_id: str, stage: str, lead: float = 4) -> dict[str, Any]:
    spec = copy.deepcopy(CLEANER_SPEC)
    spec.update(id=spec_id, model=spec_id, stage=stage)
    spec["lead_time_months"] = {
        "value": lead,
        "estimate": "test",
        "confidence": "low",
        "interval": [lead, lead],
    }
    return spec


def _with_lines(state: FactoryState, stages: list[str]) -> FactoryState:
    """The state with a line and an ordered machine for each of these steps."""
    decisions: list[dict[str, Any]] = []
    for stage in stages:
        key = stage.upper()[:4]
        decisions += [
            {"action": "schedule_removal", "stage": stage, "removal_round": 19},
            {"action": "add_machine_spec", "spec": _spec(f"SPEC-{key}", stage)},
            {"action": "add_line", "stage": stage, "line": {"id": f"L-{key}-1"}},
            {
                "action": "order_machine",
                "machine_id": f"M-{key}-1",
                "spec_id": f"SPEC-{key}",
                "zone_id": "Z-WH",
                "line_id": f"L-{key}-1",
                "install_start_round": 20,  # after the legacy line stops (round 19)
            },
        ]
    new, _, rejected = apply_decisions(state, decisions)
    assert not rejected, rejected
    return new


def _shown(groups: list[tuple[str, str, list[CatalogEntry]]]) -> dict[str, int]:
    return {step: len(entries) for step, _, entries in groups}


# ---------------------------------------------------------------------- the real catalog


@pytest.mark.parametrize(
    "case",
    ["start", "pelleting and coating ordered", "cleaning is the bottleneck", "all ordered"],
)
def test_pelleting_and_coating_are_always_in_the_briefing(case: str) -> None:
    catalog = ResearchCatalog.load(CATALOG)
    state = FactoryState.load(SCENARIO)
    report = None
    if case in ("pelleting and coating ordered", "cleaning is the bottleneck"):
        state = _with_lines(state, ["pelleting", "coating"])
    if case == "cleaning is the bottleneck":
        report = SimpleNamespace(bottleneck=FlowStage.CLEANING_CALIBRATION)
    if case == "all ordered":
        state = _with_lines(
            state,
            [
                "cleaning_calibration",
                "grinding",
                "steeping",
                "pelleting",
                "coating",
                "packing",
                "palletizing",
            ],
        )
    groups = briefing_selection(catalog, state, report, CAP)  # type: ignore[arg-type]
    shown = _shown(groups)
    assert shown.get("pelleting", 0) >= 1 and shown.get("coating", 0) >= 1, shown
    assert sum(shown.values()) <= CAP
    text = briefing_text(catalog, state, CAP, 6, report)  # type: ignore[arg-type]
    assert "### pelleting (" in text and "### coating (" in text
    if report is not None:
        assert groups[0][0] == "cleaning_calibration"
        assert groups[0][1] == "bottleneck last round"


def test_the_briefing_stays_within_its_cap_and_size() -> None:
    """The cap counts entries; showing at most three models per entry keeps the section
    about as long as it was with fewer pages."""
    catalog = ResearchCatalog.load(CATALOG)
    state = FactoryState.load(SCENARIO)
    groups = briefing_selection(catalog, state, None, CAP)
    assert sum(len(e) for _, _, e in groups) == CAP
    assert len(briefing_text(catalog, state, CAP, 6)) < 36_000


# ---------------------------------------------------------------------- the rules


def _entry(step: str, name: str, *, pdf: bool = False, notes: str = "Industrial.") -> CatalogEntry:
    return CatalogEntry(
        id=f"{step}-{name}",
        url=f"https://example.com/{step}/{name}",
        supplier=name,
        products=[
            {
                "model": name,
                "kind": "machine",
                "stages": [step],
                "figures": [{"name": "capacity", "value": 1, "unit": "t/h"}],
            }
        ],
        notes=notes,
        pdf=pdf,
        fetched=date(2026, 12, 21),
        run_id="x",
        round=1,
        agent_id="S-PE",
    )


def _catalog(tmp_path: Path, entries: list[CatalogEntry]) -> ResearchCatalog:
    catalog = ResearchCatalog(tmp_path)
    for e in entries:
        catalog.save(e)
    return catalog


def test_steps_take_turns_in_order_of_priority(tmp_path: Path) -> None:
    steps = ["cleaning_calibration", "pelleting", "coating", "packing", "utilities"]
    catalog = _catalog(tmp_path, [_entry(s, f"{s}-{i}") for s in steps for i in range(4)])
    state = FactoryState.load(SCENARIO)
    groups = briefing_selection(catalog, state, None, 5)
    assert _shown(groups) == {s: 1 for s in steps}  # one each before anyone gets two
    assert [g[0] for g in groups][-1] == "utilities"  # an area: the rest
    # The bottleneck comes first, then the steps without equipment in flow order.
    report = SimpleNamespace(bottleneck=FlowStage.PACKING)
    groups = briefing_selection(catalog, state, report, 2)  # type: ignore[arg-type]
    assert [g[0] for g in groups] == ["packing", "cleaning_calibration"]
    # A step with ordered equipment drops to the rest, behind the open steps.
    ordered = _with_lines(state, ["cleaning_calibration"])
    order = [g[0] for g in briefing_selection(catalog, ordered, None, 5)]
    assert order == ["pelleting", "coating", "packing", "cleaning_calibration", "utilities"]


def test_a_step_with_no_slack_left_comes_first(tmp_path: Path) -> None:
    state = FactoryState.load(SCENARIO)
    slow, _, _ = apply_decisions(
        state, [{"action": "add_machine_spec", "spec": _spec("SPEC-SLOW", "coating", lead=30)}]
    )
    assert urgent_steps(slow, None)["coating"].startswith("no slack left")
    assert "coating" not in urgent_steps(state, None)
    catalog = _catalog(tmp_path, [_entry("cleaning_calibration", "a"), _entry("coating", "b")])
    groups = briefing_selection(catalog, slow, None, 1)
    assert [g[0] for g in groups] == ["coating"]


def test_within_a_step_industrial_scale_and_datasheets_come_first(tmp_path: Path) -> None:
    lab_pdf = _entry("pelleting", "lab-pdf", pdf=True, notes="Laboratory scale, batch of 100 g.")
    page = _entry("pelleting", "industrial-page", notes="Industrial line.")
    pdf = _entry("pelleting", "industrial-pdf", pdf=True, notes="Industrial line.")
    pilot = _entry("pelleting", "pilot", notes="Pilot scale; not industrial.")
    catalog = _catalog(tmp_path, [lab_pdf, page, pdf, pilot])
    state = FactoryState.load(SCENARIO)
    [(_, _, entries)] = briefing_selection(catalog, state, None, 4)
    assert [e.supplier for e in entries] == [
        "industrial-pdf",
        "industrial-page",
        "lab-pdf",
        "pilot",
    ]
    assert small_scale(pilot) and small_scale(lab_pdf) and not small_scale(pdf)
    # In the laboratory areas scale does not rank: a datasheet still comes first.
    lab = _catalog(
        tmp_path / "lab",
        [
            _entry("lab", "page", notes="Industrial."),
            _entry("lab", "pdf", pdf=True, notes="Laboratory X-ray."),
        ],
    )
    [(_, _, entries)] = briefing_selection(lab, state, None, 2)
    assert [e.supplier for e in entries] == ["pdf", "page"]
