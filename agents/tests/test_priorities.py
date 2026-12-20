"""Research in the project manager's order, ordered equipment first, and what each
stage leaves for the next (discussion and review are not cut for research)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import CLEANER_SPEC, MockLLM
from ubs_agents.llm.types import LLMRequest, LLMResult
from ubs_agents.stages import order_dependencies
from ubs_sim import FactoryState

from .conftest import SCENARIO, make_orchestrator


def _plan(*tasks: tuple[str, str, str | None]) -> dict[str, Any]:
    return {
        "tasks": [
            {
                "id": tid,
                "agent": agent,
                "what": f"Mock task {tid}",
                "why": "Mock",
                "equipment": True,
                "for_order": for_order,
            }
            for tid, agent, for_order in tasks
        ]
    }


def _proposal_order(llm: MockLLM) -> list[str]:
    return [r.agent_id for r in llm.requests if r.stage == "proposals" and r.attempt == 1]


def test_research_runs_in_the_plans_order(tmp_path, config: AgentConfig) -> None:
    plan = _plan(("R1", "S-OT", None), ("R2", "S-PE", None))
    llm = MockLLM(overrides={(1, None, "research_plan"): plan})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="order")
    order = _proposal_order(llm)
    assert order[:2] == ["S-OT", "S-PE"]  # by task priority, not by role
    assert set(order[2:]) >= {"S-PM"}  # members without tasks come after


class RoundRunsShort(MockLLM):
    """The round's budget runs out at the second research call."""

    def complete(self, request: LLMRequest) -> LLMResult:
        if request.stage == "proposals" and len(_proposal_order(self)) == 1:
            raise BudgetExceeded("round", 1.0, 0.1)
        return super().complete(request)


def test_the_least_important_tasks_are_cut(tmp_path, config: AgentConfig) -> None:
    plan = _plan(("R1", "S-OT", None), ("R2", "S-PE", None))
    llm = RoundRunsShort(overrides={(1, None, "research_plan"): plan})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    run = orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="cut")
    assert run.status == "completed"
    log = (tmp_path / "runs" / "cut" / "log" / "round_01.md").read_text()
    assert "research stopped before S-PE" in log and "tasks cut: R2" in log
    assert any(r.stage == "decision" for r in llm.requests)  # the round still decides


def _ordered_cleaner(tmp_path: Path) -> Path:
    """The greenfield scenario with a cleaner ordered in round 1 and no utility units."""
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    step = next(s for s in data["process_steps"] if s["stage"] == "cleaning_calibration")
    step["legacy"]["removal_round"] = 15
    step["lines"] = [{"id": "L-CLN-1", "name": "Cleaning line 1"}]
    data["machine_catalog"] = [CLEANER_SPEC]
    data["machines"] = [
        {
            "id": "M-CLN-1",
            "spec_id": CLEANER_SPEC["id"],
            "zone_id": "Z-WH",
            "line_id": "L-CLN-1",
            "ordered_round": 1,
            "install_start_round": 15,
        }
    ]
    path = tmp_path / "ordered.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_order_dependencies_name_the_missing_supply(tmp_path) -> None:
    state = FactoryState.load(_ordered_cleaner(tmp_path))
    [(machine, text)] = order_dependencies(state)
    assert machine == "M-CLN-1"
    assert "ready in round 17" in text and "power 45 kW (ready by then: 0 of 45 kW)" in text
    assert order_dependencies(FactoryState.load(SCENARIO)) == []  # nothing ordered


def test_the_plan_puts_ordered_equipment_first(tmp_path, config: AgentConfig) -> None:
    without = _plan(("R1", "S-PE", None), ("R2", "S-OT", None))
    with_it = _plan(("R1", "S-PE", None), ("R2", "S-OT", "M-CLN-1"))
    llm = MockLLM(overrides={(1, None, "research_plan"): [without, with_it]})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(_ordered_cleaner(tmp_path), rounds=1, seed=1, max_usd=20, run_id="dep")

    first, retry = [r for r in llm.requests if r.stage == "research_plan"]
    assert "M-CLN-1 (Mock Cleaner 4) is ready in round 17" in str(first.messages)
    feedback = retry.messages[-1]["content"][0]["content"]
    assert "ordered equipment:" in feedback and "M-CLN-1" in feedback
    # The code puts the task for the ordered machine first, so S-OT researches first.
    assert _proposal_order(llm)[0] == "S-OT"
    log = (tmp_path / "runs" / "dep" / "log" / "round_01.md").read_text()
    assert "tasks for ordered equipment moved first: R2" in log


def test_a_plan_that_ignores_ordered_equipment_is_kept_and_noted(tmp_path, config) -> None:
    without = _plan(("R1", "S-PE", None))
    llm = MockLLM(overrides={(1, None, "research_plan"): without})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(_ordered_cleaner(tmp_path), rounds=1, seed=1, max_usd=20, run_id="dep2")
    log = (tmp_path / "runs" / "dep2" / "log" / "round_01.md").read_text()
    assert "research plan: ordered equipment:" in log  # noted, not a failed plan
    assert _proposal_order(llm)[0] == "S-PE"


def test_each_stage_leaves_the_next_ones_their_reserve(
    tmp_path, config: AgentConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, set[float]] = {}
    original = AgentCaller.call

    def spy(self: AgentCaller, **kwargs: Any) -> Any:
        seen.setdefault(kwargs["stage"], set()).add(kwargs.get("reserve", 0.0))
        return original(self, **kwargs)

    monkeypatch.setattr(AgentCaller, "call", spy)
    orchestrator, _, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="reserves")
    limits = config.limits
    research = limits.decision_reserve_usd + limits.discussion_reserve_usd
    assert seen["research_plan"] == {research}
    assert seen["proposals"] == {research}
    assert seen["discussion"] == {limits.decision_reserve_usd}
    assert seen["decision"] == {limits.review_reserve_usd}
    assert limits.max_usd_per_round == 3.5
