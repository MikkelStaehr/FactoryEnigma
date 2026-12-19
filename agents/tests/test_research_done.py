"""When a research task is done: an equipment task is found only with its technical
numbers from a fetched datasheet; the process engineer compares with today's plant."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ubs_agents.briefing import state_summary
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MOCK_URL, MockLLM
from ubs_agents.llm.types import LLMRequest, WebResult
from ubs_agents.roles import active_agents, role_prompt
from ubs_agents.sources import SourceRegistry
from ubs_sim import FactoryState
from ubs_sim.enums import StaffRole

from .conftest import SCENARIO, make_orchestrator

SHEET = "https://supplier.example/cleaner-datasheet.pdf"


def _log(tmp_path: Path, run_id: str) -> str:
    return (tmp_path / "runs" / run_id / "log" / "round_01.md").read_text(encoding="utf-8")


def _research(tmp_path: Path, run_id: str) -> str:
    return _log(tmp_path, run_id).split("## Research")[1].split("\n## ")[0]


def _found(datasheets: list[str]) -> Any:
    def answer(request: LLMRequest) -> dict[str, Any]:
        return {
            "research": [
                {
                    "task_id": t["id"],
                    "status": "found",
                    "findings": "4 t/h, 15 kW, 3 x 2 x 2.5 m, EUR 850,000.",
                    "queries": [f"mock search {t['id']}"],
                    "sources": [MOCK_URL],
                    "datasheets": datasheets,
                }
                for t in request.meta["tasks"]
            ]
        }

    return answer


def _retry_feedback(llm: MockLLM, agent: str) -> str:
    retry = next(r for r in llm.requests if r.agent_id == agent and r.attempt == 2)
    return retry.messages[-1]["content"][0]["content"]


def test_the_research_prompt_states_when_an_equipment_task_is_done(tmp_path, config):
    llm = MockLLM()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="goal")
    pe = next(r for r in llm.requests if r.agent_id == "S-PE" and r.stage == "proposals")
    task = pe.messages[0]["content"][-1]["text"]
    flat = " ".join(task.split())
    assert "- [R1] [equipment] " in task
    assert "An equipment task is done when" in flat
    assert "keep searching and fetching until the task is done" in flat
    plan = next(r for r in llm.requests if r.stage == "research_plan")
    assert "`equipment: true`" in plan.messages[0]["content"][-1]["text"]
    # The mock fetched its datasheet: the task is found.
    assert "| fundet |" in _research(tmp_path, "goal")


def test_found_without_a_datasheet_is_sent_back_then_counted_as_partial(tmp_path, config):
    llm = MockLLM(overrides={(1, "S-PE", "proposals"): _found([])})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="nosheet")
    feedback = _retry_feedback(llm, "S-PE")
    assert "an equipment task is found only with capacity, kW and dimensions" in feedback
    research = _research(tmp_path, "nosheet")
    r1 = next(line for line in research.splitlines() if line.startswith("| R1 |"))
    assert "| delvist |" in r1  # not "fundet", and not "ikke udført": the research was done


def test_a_datasheet_that_was_not_fetched_does_not_count(tmp_path, config):
    llm = MockLLM(overrides={(1, "S-PE", "proposals"): _found([SHEET])})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="unfetched")
    assert f"['{SHEET}'] were not fetched with web_fetch" in _retry_feedback(llm, "S-PE")


def test_other_tasks_are_found_without_a_datasheet(tmp_path, config):
    plan = {
        "tasks": [
            {"id": "R1", "agent": "S-PE", "what": "Electricity price", "why": "Opex"},
        ]
    }
    llm = MockLLM(
        overrides={
            (1, "S-PM", "research_plan"): plan,
            (1, "S-PE", "proposals"): _found([]),
        }
    )
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="other")
    assert not any(r.agent_id == "S-PE" and r.attempt == 2 for r in llm.requests)
    assert "| fundet |" in _research(tmp_path, "other")


def test_a_searched_page_that_is_fetched_later_counts_as_fetched() -> None:
    registry = SourceRegistry()
    first = registry.add([WebResult(SHEET, "Sheet", "search")], 1, "S-PE")
    assert len(first) == 1 and not registry.was_fetched(SHEET)
    again = registry.add([WebResult(SHEET, "Sheet", "search")], 1, "S-PE")
    assert again == []
    fetched = registry.add([WebResult(SHEET + "/", "Sheet", "fetch")], 2, "S-PE")
    assert [s.kind for s in fetched] == ["fetch"]  # stored again, so a resume knows it
    assert registry.was_fetched(SHEET)
    assert registry.add([WebResult(SHEET, "Sheet", "fetch")], 2, "S-PE") == []


def test_the_briefing_shows_todays_capacity_and_the_engineer_compares(
    config: AgentConfig,
) -> None:
    text = state_summary(FactoryState.load(SCENARIO))
    assert (
        "- pelleting: legacy running, removal not scheduled, capacity 4,250 raw t per "
        "campaign = 0.99 raw t per working hour" in text
    )
    assert "- coating: legacy running, removal not scheduled, capacity 3,300 raw t per year" in (
        text
    )
    agents = active_agents(FactoryState.load(SCENARIO))
    prompt = role_prompt(next(a for a in agents if a.role is StaffRole.PROCESS_ENGINEER))
    assert "compare a capacity you find with the legacy line's capacity" in prompt
    assert "laboratory or pilot model" in prompt
