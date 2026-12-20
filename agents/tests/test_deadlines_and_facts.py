"""Order deadlines in the briefing (facts only), and the known facts in the notebook."""

from __future__ import annotations

from typing import Any

import yaml

from ubs_agents.briefing import deadlines_text, latest_order_round
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import CLEANER_SPEC, MockLLM
from ubs_sim import FactoryState

from .conftest import SCENARIO, make_orchestrator


def test_latest_order_round() -> None:
    # Ordered in round 7 with 10 months' lead time: delivered in 17, ready after 3 more.
    assert latest_order_round(20, 10, 3) == 7
    assert latest_order_round(20, 4, 2) == 14
    assert latest_order_round(5, 10, 3) is None  # no round is early enough


def _state_with_ordered_cleaner() -> FactoryState:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["current_round"] = 7
    step = next(s for s in data["process_steps"] if s["stage"] == "cleaning_calibration")
    step["legacy"]["removal_round"] = 15
    step["lines"] = [{"id": "L-CLN-1", "name": "1"}, {"id": "L-CLN-2", "name": "2"}]
    data["machine_catalog"] = [CLEANER_SPEC]  # lead 4 months, default commissioning 2
    data["machines"] = [
        {
            "id": "M-CLN-1",
            "spec_id": CLEANER_SPEC["id"],
            "zone_id": "Z-WH",
            "line_id": "L-CLN-1",
            "ordered_round": 7,
            "install_start_round": 15,
        }
    ]
    return FactoryState.model_validate(data)


def test_deadlines_are_facts_per_step_and_supply() -> None:
    text = deadlines_text(_state_with_ordered_cleaner())
    assert text.startswith("## Order deadlines")
    assert (
        "cleaning_calibration (campaign step; legacy removed r15): needed by r20 (C2 starts)"
        in text
    )
    assert "Ordered: M-CLN-1 on L-CLN-1, ready r17 (3 round(s) before r20)." in text
    assert "Lines without an ordered machine: L-CLN-2." in text
    assert "for r20: order by r14 (slack 7 round(s))" in text
    assert "coating (year-round step; legacy removal not scheduled): needed by r19" in text
    assert "pelleting" in text and "No machine spec in the catalog: lead time unknown." in text
    # Supply: what the ordered machine needs and by when a unit must be ordered.
    assert "power: ordered machines need M-CLN-1 45 kW from r17; ordered units: none" in text
    assert "Short by 45 kW from r17" in text and "lead 6 months: order by r9 (slack 2" in text
    assert "heat: ordered units: none ordered. No ordered machine needs it yet." in text
    for word in ("should", "recommend", "must order"):
        assert word not in text.lower()  # facts only


def test_no_deadlines_after_the_last_campaign_starts() -> None:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["current_round"] = 33
    data["staff"] = []
    for step in data["process_steps"]:
        step["legacy"]["removal_round"] = 19
    assert deadlines_text(FactoryState.model_validate(data)) == ""


def _decision(facts: list[str], close: list[str] | None = None) -> dict[str, Any]:
    return {
        "decisions": [],
        "add_facts": facts,
        "close_facts": [{"item": i, "reason": "no longer holds"} for i in close or []],
    }


def test_known_facts_from_the_config_and_the_project_manager(tmp_path, config) -> None:
    llm = MockLLM(
        overrides={
            (1, None, "decision"): _decision(["Z-WH has 10 m clear height (state)."]),
            (2, None, "decision"): _decision([], close=["F2"]),
        }
    )
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=3, seed=1, max_usd=20, run_id="facts")

    seed = config.known_facts[0]
    first = next(r for r in llm.requests if r.round == 1 and r.stage == "proposals")
    assert f"[F1] {seed}" in str(first.messages)
    assert store.get_round("facts", 1).notebook["facts"] == [
        seed,
        "Z-WH has 10 m clear height (state).",
    ]
    second = next(r for r in llm.requests if r.round == 2)
    assert "[F2] Z-WH has 10 m clear height (state)." in str(second.messages)
    # Closed in round 2; the config's fact stays.
    assert store.get_round("facts", 2).notebook["facts"] == [seed]


def test_known_facts_have_a_cap(tmp_path, config: AgentConfig) -> None:
    config = config.model_copy(deep=True)
    config.limits.notebook_max_facts = 2  # the config's fact and one more
    llm = MockLLM(overrides={(1, None, "decision"): _decision(["Fact A.", "Fact B."])})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="cap")

    retry = next(r for r in llm.requests if r.stage == "decision" and r.attempt == 2)
    assert "known facts: 3 after this decision, at most 2" in str(retry.messages[-1])
    assert store.get_round("cap", 1).notebook["facts"] == [config.known_facts[0], "Fact A."]
    log = (tmp_path / "runs" / "cap" / "log" / "round_01.md").read_text()
    assert "known facts over the cap, left out: Fact B." in log
