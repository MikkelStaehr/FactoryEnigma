"""Research per task, estimates with a reserve, and the shared questions for UBS."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from ubs_agents.answers import add_spec_rows
from ubs_agents.briefing import briefing
from ubs_agents.cli import main
from ubs_agents.config import AgentConfig
from ubs_agents.estimates import free_budget_eur
from ubs_agents.llm.anthropic_client import search_queries
from ubs_agents.llm.mock import MOCK_URL, MockLLM
from ubs_agents.llm.types import LLMRequest
from ubs_agents.scenario_values import catalog
from ubs_agents.schemas import Notebook
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim import FactoryState

from .conftest import REPO_ROOT, SCENARIO, make_orchestrator

QUESTIONS = REPO_ROOT / "data" / "questions_for_ubs.md"


def _log(tmp_path: Path, run_id: str) -> str:
    return (tmp_path / "runs" / run_id / "log" / "round_01.md").read_text(encoding="utf-8")


def _section(log: str, heading: str) -> str:
    return log.split(f"## {heading}")[1].split("\n## ")[0]


# ------------------------------------------------------------------ research


def test_every_task_needs_its_own_search_and_the_agent_sets_the_status(tmp_path, config):
    two_tasks = {
        "tasks": [
            {"id": "R1", "agent": "S-PE", "what": "Cleaner datasheets", "why": "Spec"},
            {"id": "R2", "agent": "S-PE", "what": "Pelleting datasheets", "why": "Spec"},
        ]
    }

    def shared_search(tasks: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "research": [
                {
                    "task_id": t["id"],
                    "status": "partial",
                    "findings": "Capacity 4 t/h; no price.",
                    "queries": ["mock search R1"],
                    "sources": [MOCK_URL],
                    "nothing_found_reason": "No price: suppliers quote on request.",
                }
                for t in tasks
            ]
        }

    def own_searches(tasks: list[dict[str, Any]]) -> dict[str, Any]:
        answer = shared_search(tasks)
        for item in answer["research"]:
            item["queries"] = [f"mock search {item['task_id']}"]
        return answer

    llm = MockLLM(
        overrides={
            (1, "S-PM", "research_plan"): two_tasks,
            (1, "S-PE", "proposals"): [
                shared_search(two_tasks["tasks"]),
                own_searches(two_tasks["tasks"]),
            ],
        }
    )
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="own")
    retry = next(r for r in llm.requests if r.agent_id == "S-PE" and r.attempt == 2)
    assert "every task needs a search of its own" in retry.messages[-1]["content"][0]["content"]
    research = _section(_log(tmp_path, "own"), "Research")
    assert "| R1 | S-PE |" in research and "| R2 | S-PE |" in research
    assert research.count("| delvist |") == 2  # the agent's own status, not "fundet"
    assert "«mock search R2»" in research


def test_partial_or_nothing_found_must_say_what_is_missing(tmp_path, config):
    def no_reason(request: LLMRequest) -> dict[str, Any]:
        return {
            "research": [
                {
                    "task_id": t["id"],
                    "status": "nothing_found",
                    "findings": "",
                    "queries": [f"mock search {t['id']}"],
                }
                for t in request.meta["tasks"]
            ]
        }

    llm = MockLLM(overrides={(1, "S-PE", "proposals"): no_reason})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="why")
    retry = next(r for r in llm.requests if r.agent_id == "S-PE" and r.attempt == 2)
    assert "exactly what was not found and why" in retry.messages[-1]["content"][0]["content"]
    assert "| ikke udført |" in _section(_log(tmp_path, "why"), "Research")


def test_search_queries_are_read_from_server_tool_calls():
    content = [
        {"type": "server_tool_use", "name": "web_search", "input": {"query": "Petkus datasheet"}},
        {"type": "server_tool_use", "name": "web_fetch", "input": {"url": "https://x.example"}},
        {"type": "text", "text": "done"},
    ]
    assert search_queries(content) == ["Petkus datasheet"]


# ------------------------------------------------------------------ estimates


def _unit(unit_id: str, kind: str, price: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": "order_utility_unit",
        "unit": {
            "id": unit_id,
            "kind": kind,
            "description": f"{kind} unit",
            "capacity": {"value": 300, "source": MOCK_URL},
            "price_eur": price,
            "lead_time_months": {
                "value": 3,
                "estimate": "Comparable units",
                "interval": [2, 5],
                "confidence": "medium",
            },
            "useful_life_years": {"value": 20, "estimate": "Typical", "confidence": "high"},
        },
    }


def _ot_orders(*decisions: dict[str, Any]) -> dict[str, Any]:
    return {
        "proposals": [
            {
                "id": "P1",
                "title": "Utilities",
                "decisions": list(decisions),
                "rationale": "Utilities ready before the machines.",
            }
        ]
    }


def test_an_estimate_needs_a_confidence_and_a_price_an_interval(tmp_path, config):
    bare = {"value": 150_000, "estimate": "Comparable transformers"}
    full = {**bare, "interval": [120_000, 200_000], "confidence": "medium"}
    llm = MockLLM(
        overrides={
            (1, "S-OT", "proposals"): [
                _ot_orders(_unit("U-PWR-1", "power", bare)),
                _ot_orders(_unit("U-PWR-1", "power", full)),
            ]
        }
    )
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="conf")
    retry = next(r for r in llm.requests if r.agent_id == "S-OT" and r.attempt == 2)
    feedback = retry.messages[-1]["content"][0]["content"]
    assert "unit.price_eur needs a confidence (low, medium or high) and an interval" in feedback
    estimates = _section(_log(tmp_path, "conf"), "Estimater")
    assert "| unit.price_eur | 150,000 | 120,000-200,000 | middel |" in estimates


CATALOG_PRICE = {
    "value": 150_000,
    "estimate": "Price catalog, utilities: a 1 MVA station",
    "interval": [1e5, 2e5],
    "confidence": "low",
}


def _feedback(llm: MockLLM, agent_id: str) -> list[str]:
    return [
        r.messages[-1]["content"][0]["content"]
        for r in llm.requests
        if r.agent_id == agent_id and r.attempt == 2
    ]


def test_estimating_technical_data_without_searching_is_sent_back(tmp_path, config):
    order = _unit("U-PWR-1", "power", CATALOG_PRICE)
    order["unit"]["capacity"] = {"value": 300, "estimate": "Guess", "confidence": "low"}
    llm = MockLLM(overrides={(1, "S-OT", "proposals"): _ot_orders(order)}, no_search={"S-OT"})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="nosearch-est")
    [feedback] = _feedback(llm, "S-OT")
    assert "1 technical number(s) without a single web_search" in feedback


def test_prices_from_the_price_catalog_need_no_search(tmp_path, config):
    order = _unit("U-PWR-1", "power", CATALOG_PRICE)  # price, lead time and life estimated
    llm = MockLLM(overrides={(1, "S-OT", "proposals"): _ot_orders(order)}, no_search={"S-OT"})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="nosearch-price")
    assert all("without a single web_search" not in f for f in _feedback(llm, "S-OT"))


def _tight_budget(tmp_path: Path, headroom: float) -> Path:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    committed = FactoryState.load(SCENARIO).committed_capex_eur()
    data["ledger"]["capex_budget"]["budget_eur"]["value"] = committed + headroom
    path = tmp_path / "tight.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_controller_keeps_a_reserve_for_estimated_prices(tmp_path, config):
    medium = {"value": 150_000, "estimate": "Comparable", "interval": [1e5, 2e5]}
    low = {"value": 200_000, "estimate": "Comparable", "interval": [1e5, 3e5]}
    orders = _ot_orders(
        _unit("U-PWR-1", "power", {**medium, "confidence": "medium"}),
        _unit("U-HEAT-1", "heat", {**low, "confidence": "low"}),
    )
    # Both units fit the budget with EUR 50,000 to spare, but not with their reserves
    # (EUR 22,500 + 60,000). The mock controller approves everything.
    scenario = _tight_budget(tmp_path, 400_000)
    llm = MockLLM(overrides={(1, "S-OT", "proposals"): orders, (1, "S-PM", "proposals"): {}})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(scenario, rounds=1, seed=1, max_usd=20, run_id="reserve")
    retry = next(r for r in llm.requests if r.stage == "review" and r.attempt == 2)
    assert (
        "the reserve for estimated prices needs EUR 82,500"
        in (retry.messages[-1]["content"][0]["content"])
    )
    review = next(r for r in llm.requests if r.stage == "review")
    task = review.messages[0]["content"][-1]["text"]
    assert "ESTIMATE (low confidence, interval EUR 100,000-300,000" in task
    assert "reserve EUR 60,000" in task
    statuses = {d.payload.get("unit", {}).get("id"): d for d in store.list_decisions("reserve", 1)}
    assert statuses["U-PWR-1"].status == "applied"
    assert statuses["U-HEAT-1"].status == "rejected_by_controller"
    assert "does not cover the reserve" in statuses["U-HEAT-1"].reason
    report = _section(_log(tmp_path, "reserve"), "Runderapport")
    assert "Reserve for estimerede priser EUR 22,500" in report
    # The round record keeps the reserve and the free budget after it (for the GUI).
    saved = store.get_round("reserve", 1)
    after = store.load_state("reserve", 1)
    assert saved.reserve_eur == pytest.approx(22_500)
    assert saved.free_after_reserve_eur == pytest.approx(free_budget_eur(after) - 22_500)


def test_briefing_shows_the_reserve_and_the_questions_for_ubs(config: AgentConfig):
    state = FactoryState.load(SCENARIO)
    questions = QuestionsFile.load(QUESTIONS)
    text = briefing(state, None, Notebook(), questions, config.estimate_reserve)
    assert "Reserve for undelivered equipment bought at estimated prices: EUR 0" in text
    assert "high +5%, medium +15%, low +30%" in text
    assert "Q-001: Hvad er råvarens værdi pr. ton? -> 1.000.000 DKK/t" in text
    assert "do not ask again" in text and "Q-002:" in text


# ------------------------------------------------------------------ questions for UBS


def test_the_shared_questions_file_is_in_its_own_format():
    text = QUESTIONS.read_text(encoding="utf-8")
    parsed = QuestionsFile.parse(text, QUESTIONS)
    assert parsed.render() == text  # stable: rewriting the file changes nothing
    assert [q.id for q in parsed.answered] == ["Q-001", "Q-002", "Q-026", "Q-027", "Q-028"]
    assert len(parsed.open) >= 8 and not parsed.pending()
    values = catalog(SCENARIO.read_text(encoding="utf-8"))
    for q in parsed.open:
        assert q.estimate, q.id
        assert set(q.paths) <= set(values), q.id


def test_new_questions_get_an_id_an_estimate_and_are_not_repeated(tmp_path, config):
    questions = tmp_path / "questions_for_ubs.md"
    shutil.copy(QUESTIONS, questions)

    def story(request: LLMRequest) -> dict[str, Any]:
        asked = [
            ("Hvad er råvarens værdi pr. ton?", "1.000.000 DKK/t", []),  # answered already
            ("Hvad er pilleringens masseudbytte?", "3,0 som i dag", []),
            ("Hvor høj er hallen?", "10 m", ["site.buildings[B-MAIN].ceiling_height_m"]),
        ]
        return {
            "ubs_questions": [
                {"index": 0, "question": q, "estimate": e, "affects": a} for q, e, a in asked
            ]
        }

    llm = MockLLM(overrides={(None, None, "log"): story})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.questions_file = questions
    expected = QuestionsFile.load(questions).next_id()  # after the ones already in the file
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="ubs")
    parsed = QuestionsFile.load(questions)
    first = parsed.find("Hvad er pilleringens masseudbytte?")
    new = parsed.find("Hvor høj er hallen?")
    assert first is not None and first.id == expected
    assert new is not None and new.id == f"Q-{int(expected[2:]) + 1:03d}"
    assert new.estimate == "10 m"
    assert new.affects == "`site.buildings[B-MAIN].ceiling_height_m` (nu 10)"
    assert new.asked == "kørsel `ubs`, runde 1"
    assert new.answer == ""
    text = questions.read_text(encoding="utf-8")
    assert text.count("Hvor høj er hallen?") == 1  # not again in round 2
    assert text.count("Hvad er råvarens værdi pr. ton?") == 1  # answered: not reopened
    ubs = _section(_log(tmp_path, "ubs"), "Spørgsmål til UBS")
    assert f"**{new.id}** Hvor høj er hallen? *Estimat imens:* 10 m" in ubs
    assert "Hvad er råvarens værdi pr. ton? (står allerede som Q-001)" in ubs


def _answer(path: Path, question_id: str, answer: str) -> None:
    parsed = QuestionsFile.load(path)
    question = parsed.get(question_id)
    assert question is not None
    question.answer = answer
    parsed.save()


def _copies(tmp_path: Path) -> tuple[Path, Path, Path]:
    questions, scenario, spec = (
        tmp_path / "questions_for_ubs.md",
        tmp_path / "scenario.yaml",
        tmp_path / "SPEC.md",
    )
    shutil.copy(QUESTIONS, questions)
    shutil.copy(SCENARIO, scenario)
    shutil.copy(REPO_ROOT / "SPEC.md", spec)
    return questions, scenario, spec


def test_apply_answers_shows_the_changes_before_making_them(tmp_path, capsys):
    questions, scenario, spec = _copies(tmp_path)
    q_yield = next(q for q in QuestionsFile.load(questions).open if "masseudbytte" in q.text)
    assert q_yield.paths[0] == "sim_params.mass_yield.pelleting"
    _answer(questions, q_yield.id, "Pillering giver 2,8 kg pr. kg frø.")
    args = [
        "apply-answers",
        "--mock",
        "--questions",
        str(questions),
        "--scenario",
        str(scenario),
        "--spec",
        str(spec),
        "--runs-dir",
        str(tmp_path / "runs"),
    ]
    before = (questions.read_text(), scenario.read_text(), spec.read_text())

    assert main(args) == 0
    shown = capsys.readouterr().out
    assert "sim_params.mass_yield.pelleting: 3 (estimat) -> 2.8   «2,8»" in shown
    assert "Intet er ændret endnu" in shown
    assert (questions.read_text(), scenario.read_text(), spec.read_text()) == before

    assert main([*args, "--apply"]) == 0
    values = catalog(scenario.read_text())
    assert values["sim_params.mass_yield.pelleting"].value == 2.8
    assert values["sim_params.mass_yield.pelleting"].source == "SPEC.md#answers-from-ubs"
    parsed = QuestionsFile.load(questions)
    applied = parsed.get(q_yield.id)
    assert applied in parsed.answered
    assert applied.applied.startswith(f"{date.today().isoformat()}: `sim_params.mass_yield")
    assert f"| {q_yield.id} |" in spec.read_text().split("## Answers from UBS")[1]
    FactoryState.load(scenario)  # still a valid scenario

    assert main(args) == 0  # nothing left to apply
    assert "Ingen nye svar fra UBS" in capsys.readouterr().out


def test_apply_answers_does_nothing_if_the_files_changed_after_the_preview(tmp_path, capsys):
    questions, scenario, spec = _copies(tmp_path)
    q_ops = next(q for q in QuestionsFile.load(questions).open if "operatører" in q.text)
    _answer(questions, q_ops.id, "Rensning bruger 3 operatører pr. skift.")
    args = ["apply-answers", "--mock", "--questions", str(questions), "--scenario"]
    args += [str(scenario), "--spec", str(spec), "--runs-dir", str(tmp_path / "runs")]
    assert main(args) == 0
    _answer(questions, q_ops.id, "Rensning bruger 4 operatører pr. skift.")
    before = scenario.read_text()
    assert main([*args, "--apply"]) == 1
    assert "intet er ændret" in capsys.readouterr().out
    assert scenario.read_text() == before


def test_legacy_numbers_stay_estimates_that_cite_the_answer(tmp_path):
    questions, scenario, spec = _copies(tmp_path)
    q_ops = next(q for q in QuestionsFile.load(questions).open if "operatører" in q.text)
    _answer(questions, q_ops.id, "Rensning bruger 3 operatører pr. skift.")
    args = ["apply-answers", "--mock", "--questions", str(questions), "--scenario"]
    args += [str(scenario), "--spec", str(spec), "--runs-dir", str(tmp_path / "runs")]
    assert main(args) == 0 and main([*args, "--apply"]) == 0
    legacy = catalog(scenario.read_text())[q_ops.paths[0]]
    assert legacy.value == 3
    assert legacy.estimate.startswith(f"UBS answer {q_ops.id} (SPEC.md#answers-from-ubs)")


def test_spec_rows_go_under_the_answers_table():
    spec = "# S\n\n## Answers from UBS\n\nText.\n\n| A | B |\n|---|---|\n\n## Next\n"
    out = add_spec_rows(spec, ["| 1 | 2 |"])
    assert "|---|---|\n| 1 | 2 |\n\n## Next" in out


def test_the_web_export_and_the_briefing_agree_on_ubs_price_answers(tmp_path: Path) -> None:
    """ubs-sim export-web marks the price catalog with the UBS answers on prices by its
    own copy of the briefing's rule (the simulator cannot import the agents)."""
    from ubs_agents.price_catalog import ubs_price_answers
    from ubs_sim.export_registers import ubs_price_answers as exported

    extra = tmp_path / "questions.md"
    shutil.copy(REPO_ROOT / "data" / "questions_for_ubs.md", extra)
    questions = QuestionsFile.load(extra)
    questions.add("Hvad kostede jeres pilleringslinje?", "3,5 mio. EUR", "", "run", 1)
    questions.add("Hvor mange skift kører I?", "3", "", "run", 1)
    for q in questions.open[-2:]:
        q.answer = "Svar fra Mikkel"
    questions.save()
    for path in (REPO_ROOT / "data" / "questions_for_ubs.md", extra):
        briefing_ids = [q.id for q in ubs_price_answers(QuestionsFile.load(path))]
        assert sorted(q["id"] for q in exported(path)) == sorted(briefing_ids), path
    assert len(exported(extra)) == len(exported(REPO_ROOT / "data" / "questions_for_ubs.md")) + 1
