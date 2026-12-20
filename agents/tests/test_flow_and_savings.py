"""The flow and lot quality in the briefing, and the savings per round: the research
catalog only in research calls, medium effort where the catalog covers a task, a larger
output cap for research, and slips fixed by the code instead of a retry."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from ubs_agents.briefing import flow_text
from ubs_agents.config import AgentConfig
from ubs_agents.deadlines import deadlines_text
from ubs_agents.llm.mock import MOCK_URL, MockLLM
from ubs_agents.llm.types import LLMRequest
from ubs_agents.orchestrator import Orchestrator
from ubs_agents.research_catalog import CatalogEntry, ResearchCatalog
from ubs_agents.schemas import FigureClaim, ProposalsSubmission
from ubs_agents.store.jsonstore import JsonStore
from ubs_sim import FactoryState

from .conftest import SCENARIO, make_orchestrator


def _first(llm: MockLLM, stage: str, agent: str | None = None) -> LLMRequest:
    return next(
        r
        for r in llm.requests
        if r.stage == stage and (agent is None or r.agent_id == agent) and r.attempt == 1
    )


def test_the_research_catalog_is_only_in_research_calls(tmp_path, config) -> None:
    orchestrator, _, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="split")
    research = str(_first(llm, "proposals").messages[0])
    assert "## Research catalog" in research and "## Supplier websites" in research
    for stage in ("decision", "review", "discussion"):
        text = str(_first(llm, stage).messages[0])
        assert "## Research catalog" not in text and "## Supplier websites" not in text
        assert "## Price catalog" in text  # prices stay for the decision and the review


def _catalog(path: Path, stage: str, pages: int) -> None:
    catalog = ResearchCatalog(path)
    for i in range(pages):
        catalog.save(
            CatalogEntry(
                id=f"page-{stage}-{i}",
                url=f"https://example.com/{stage}/{i}",
                supplier="Example",
                products=[
                    {
                        "model": f"M{i}",
                        "kind": "machine",
                        "stages": [stage],
                        "figures": [{"name": "capacity", "value": 2, "unit": "t/h"}],
                    }
                ],
                fetched=date(2026, 12, 20),
                run_id="x",
                round=1,
                agent_id="S-PE",
            )
        )


def _plan(stage_pe: str, stage_ot: str) -> dict[str, Any]:
    return {
        "tasks": [
            {"id": "R1", "agent": "S-PE", "what": "Cleaner data", "why": "x", "stage": stage_pe},
            {"id": "R2", "agent": "S-OT", "what": "Sorter data", "why": "y", "stage": stage_ot},
        ]
    }


def test_medium_effort_and_fewer_uses_where_the_catalog_covers_the_task(tmp_path, config) -> None:
    catalog_dir = tmp_path / "catalog"
    _catalog(catalog_dir, "cleaning_calibration", 3)  # covered
    _catalog(catalog_dir, "pelleting", 2)  # not enough
    llm = MockLLM(
        overrides={(1, None, "research_plan"): _plan("cleaning_calibration", "pelleting")}
    )
    orchestrator = Orchestrator(
        config=config,
        llm=llm,
        store=JsonStore(tmp_path / "runs"),
        runs_dir=tmp_path / "runs",
        catalog_dir=catalog_dir,
    )
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="cover")
    pe, ot = _first(llm, "proposals", "S-PE"), _first(llm, "proposals", "S-OT")
    assert (pe.effort, pe.web_searches, pe.web_fetches) == ("medium", 5, 4)
    assert (ot.effort, ot.web_searches, ot.web_fetches) == ("high", 6, 6)  # as today
    assert pe.max_tokens == ot.max_tokens == config.limits.proposals_max_tokens == 24000
    log = (tmp_path / "runs" / "cover" / "log" / "round_01.md").read_text()
    assert "S-PE: the research catalog covers its tasks' steps (cleaning_calibration)" in log


def test_slips_are_fixed_by_the_code_not_sent_back() -> None:
    sub = ProposalsSubmission.model_validate({"concerns": "One concern", "questions": ""})
    assert sub.concerns == ["One concern"] and sub.questions == []
    claim = FigureClaim(name="air", value=350, estimate_rationale="Sum", confidence="low")
    assert claim.interval is None  # an interval is optional in `figures`
    bad = FigureClaim(
        name="air", value=350, estimate_rationale="Sum", confidence="low", interval=[1, 2]
    )
    assert bad.interval is None  # one that does not hold the value is left out
    sourced = FigureClaim(name="kW", value=4, source_url=MOCK_URL, confidence="high")
    assert sourced.confidence is None


def _listed_query_not_run(request: LLMRequest) -> dict[str, Any]:
    return {
        "research": [
            {
                "task_id": task["id"],
                "status": "found",
                "findings": "4 t/h, 15 kW, 3 x 2 x 2.5 m.",
                "queries": [f"mock search {task['id']}", "a query never run"],
                "sources": [MOCK_URL],
                "datasheets": [MOCK_URL],
            }
            for task in request.meta.get("tasks", [])
        ]
    }


def test_queries_not_run_are_removed_without_a_retry(tmp_path, config) -> None:
    llm = MockLLM(overrides={(1, "S-PE", "proposals"): _listed_query_not_run})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="queries")
    assert not [r for r in llm.requests if r.agent_id == "S-PE" and r.attempt == 2]
    log = (tmp_path / "runs" / "queries" / "log" / "round_01.md").read_text()
    assert "queries removed, not run in this call: a query never run" in log


def test_the_briefing_shows_the_flow_and_lot_quality(tmp_path, config) -> None:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["process_steps"].append(
        {"stage": "optical_sorting", "after": "cleaning_calibration", "lines": []}
    )
    state = FactoryState.model_validate(data)
    text = "\n".join(flow_text(state))
    assert (
        "cleaning_calibration -> optical_sorting (added after cleaning_calibration; bypassed "
        "until a line runs) -> grinding" in text
    )
    assert "pre_cleaning (after raw_receipt)" in text
    assert "priming (after steeping, for all lots)" in text
    assert "before that step's germination test" in text
    assert "one under 80 % is stopped there" in text
    assert "Materials (estimates, EUR per t of mass into the step, Q-021): pelleting 327, " in text
    assert "coating 61, packing 15. A lot carries them" in text
    assert "opex in the round it is sold (so in cost per unit)" in text
    assert "At cleaning_calibration and grinding the raw material sets the mass yield" in text
    assert "lost): none." in text
    assert "optical_sorting (campaign step; added step, no legacy)" in deadlines_text(state)

    orchestrator, _, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="quality")
    round_2 = str(next(r for r in llm.requests if r.round == 2).messages[0])
    assert "### Flow and lot quality" in round_2
    assert "- Quality: germination of what was sold" in round_2


def test_month_log_reports_quality(tmp_path, config: AgentConfig) -> None:
    orchestrator, _, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="q-log")
    log = (tmp_path / "runs" / "q-log" / "log" / "round_01.md").read_text()
    assert "Kvalitet: spireevne solgt" in log and "stoppet under salgsminimum (80 %)" in log
    assert "procestab 0.0 t · udbytte til pillering - (loft 27.0 %)" in log


def test_the_briefing_shows_where_lots_were_stopped() -> None:
    from ubs_agents.briefing import report_summary, stops_text
    from ubs_sim.engine import simulate_round

    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["current_round"] = 8  # campaign 1 starts: raw seed arrives
    data["sim_params"]["raw_germination_pct"] = {"value": 60, "estimate": "Test: poor seed"}
    state, report = simulate_round(FactoryState.model_validate(data), seed=1)
    assert "stopped under the sales minimum (80 %): after cleaning_calibration" in (
        report_summary(report)
    )
    assert stops_text(state).startswith("after cleaning_calibration ")
    assert "raw t, EUR" in stops_text(state)
    # Today's plant loses good seed in cleaning; the summary shows it and the yield cap.
    summary = report_summary(report)
    assert "process loss (good seed lost, raw t): cleaning_calibration " in summary
    assert "(cap 27.0%)" in summary and "raw seed bought EUR " in summary
