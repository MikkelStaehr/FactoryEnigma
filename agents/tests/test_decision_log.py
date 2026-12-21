"""The structured decision log, the look back on last round, the alternatives and key
assumption of each decision, the campaign retro and the notebook's lessons."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ubs_agents.briefing import notebook_text
from ubs_agents.budget import BudgetGuard
from ubs_agents.calls import AgentCaller
from ubs_agents.cli import main
from ubs_agents.config import AgentConfig
from ubs_agents.decision_log import DecisionLog, backfill, stored_registry
from ubs_agents.llm.mock import MockLLM
from ubs_agents.llm.types import LLMRequest
from ubs_agents.notebook import next_lessons
from ubs_agents.research_catalog import ResearchCatalog
from ubs_agents.retro import cap_points, retro_campaign, retro_rounds, write_retro
from ubs_agents.roles import Agent
from ubs_agents.schemas import DecisionSubmission, Notebook, RetroSubmission
from ubs_agents.sources import SourceRegistry
from ubs_agents.stages import canonical_ref, resolve_ref
from ubs_agents.store.jsonstore import JsonStore
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim.enums import StaffRole

from .conftest import SCENARIO, make_orchestrator


@pytest.fixture(scope="module")
def run19(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, JsonStore, MockLLM]:
    """One mock run through campaign 1's retro (round 19), shared by the tests below."""
    tmp = tmp_path_factory.mktemp("run19")
    orchestrator, store, llm = make_orchestrator(tmp, AgentConfig.load())
    run = orchestrator.start(SCENARIO, rounds=19, seed=1, max_usd=50, run_id="r19")
    assert run.status == "completed"
    return tmp / "runs", store, llm


def _requests(llm: MockLLM, stage: str, round_: int) -> list[LLMRequest]:
    return [r for r in llm.requests if r.stage == stage and r.round == round_]


def _task(request: LLMRequest) -> str:
    return request.messages[0]["content"][-1]["text"]


# ---------------------------------------------------------------------- the log rows


def test_every_round_has_a_decision_log_row(run19) -> None:
    _, store, _ = run19
    rows = {r.round: DecisionLog.model_validate(r.data) for r in store.list_decision_logs("r19")}
    assert sorted(rows) == list(range(1, 20))

    r2 = rows[2]
    assert r2.language == "da" and r2.mode == "full" and r2.cost_usd
    order = next(d for d in r2.decisions if d.action == "order_machine")
    assert order.payload["machine_id"] == "M-CLEAN-1"
    assert order.rationale.translated.startswith("(da) ")
    assert (
        order.controller.approve
        and order.controller.reason.translated == "(da) Mock: within budget."
    )
    assert order.price["value"] == 850_000 and order.price["confidence"] == "medium"
    assert order.alternatives[0].option.original == "Wait a month"
    assert order.alternatives[0].why_not.translated.startswith("(da) ")
    assert order.key_assumption.assumption.original == "Mock: delivery in 4 months"

    debate = r2.disagreements[0]
    assert debate.winner == "S-PE"
    assert debate.positions[0].agent == "S-PE"
    assert debate.positions[0].position.translated == "(da) 4 months is realistic"

    assert r2.research and r2.research[0].sources[0].title == "Mock cleaner datasheet"
    assert any(e.confidence == "medium" and e.rationale.translated for e in r2.estimates)
    assert r2.sources and r2.sources[0].uses

    assert rows[1].ubs_questions[0].id == "Q-001" and rows[1].ubs_questions[0].new
    assert rows[2].ubs_questions[0].id == "Q-001" and not rows[2].ubs_questions[0].new


def test_backfill_rebuilds_the_live_rows(run19) -> None:
    runs, store, _ = run19
    registry = stored_registry(
        store, "r19", ResearchCatalog.load(runs / "r19" / "research_catalog")
    )
    questions = QuestionsFile.load(runs / "r19" / "questions_for_ubs.md")
    rebuilt = backfill(store, "r19", runs, registry=registry, questions=questions)
    live = {r.round: r.data for r in store.list_decision_logs("r19")}
    assert [log.round for log in rebuilt] == sorted(live)
    for log in rebuilt:
        assert log.model_dump(mode="json") == live[log.round], log.round


def test_backfill_command_refuses_to_overwrite_without_force(tmp_path, config, capsys) -> None:
    orchestrator, store, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="bf")
    runs = str(tmp_path / "runs")
    with pytest.raises(SystemExit):
        main(["backfill-decision-log", "bf", "--runs-dir", runs])
    assert main(["backfill-decision-log", "bf", "--runs-dir", runs, "--force"]) == 0
    assert "2 runder skrevet" in capsys.readouterr().out
    rows = store.list_decision_logs("bf", 2)
    assert len(rows) == 2 and rows[0].data == rows[1].data  # live, then the same again


def test_old_answers_without_the_new_fields_still_parse() -> None:
    old = {
        "decisions": [
            {
                "decision": {"action": "set_intake_cutoff", "campaign": 1, "days_before_end": 40},
                "proposed_by": ["S-PM"],
                "rationale": "Placeholder.",
            }
        ]
    }
    sub = DecisionSubmission.model_validate(old)
    assert sub.decisions[0].alternatives == [] and sub.decisions[0].key_assumption is None
    assert sub.last_round_review is None


# ---------------------------------------------------------------------- the look back


def test_look_back_from_round_two_on_top_of_the_log(run19) -> None:
    runs, store, llm = run19
    assert "Last round's decisions" not in _task(_requests(llm, "decision", 1)[0])
    task = _task(_requests(llm, "decision", 3)[0])
    assert "Last round's decisions (round 2)" in task
    assert "applied: order_machine" in task and "rested on: Mock: delivery in 4 months" in task

    log_1 = (runs / "r19" / "log" / "round_01.md").read_text()
    log_2 = (runs / "r19" / "log" / "round_02.md").read_text()
    assert "## Tilbageblik på sidste runde" not in log_1
    assert log_2.index("## Tilbageblik på sidste runde") < log_2.index("## Kort fortalt")
    assert "- **Forventede:** (da) Mock: last round's orders placed on time." in log_2
    assert "## Alternativer og antagelser" in log_2
    assert "Hviler på: (da) Mock: delivery in 4 months" in log_2

    row = store.list_decision_logs("r19", 2)[0].data
    assert row["last_round_review"]["adjust"]["translated"] == "(da) Mock: nothing to adjust."
    assert store.list_decision_logs("r19", 1)[0].data["last_round_review"] is None


def test_a_round_one_look_back_is_dropped_and_missing_fields_are_noted(tmp_path, config) -> None:
    def decision(request: LLMRequest) -> dict[str, Any]:
        sub = MockLLM()._default_decision(request)
        sub["last_round_review"] = {
            k: "x" for k in ("expected", "happened", "assumptions", "adjust")
        }
        for item in sub["decisions"]:
            item.pop("alternatives")
        return sub

    llm = MockLLM(overrides={(None, None, "decision"): decision})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="nf")
    assert store.list_decision_logs("nf", 1)[0].data["last_round_review"] is None
    log = (tmp_path / "runs" / "nf" / "log" / "round_01.md").read_text()
    assert "the project manager gave no alternatives or no key assumption" in log


# ---------------------------------------------------------------------- proposal refs


def test_a_ref_with_extra_text_finds_its_proposal() -> None:
    proposals = {"S-OT/P2": 1, "S-PE/P1": 2, "S-PE/P1'": 3, "S-DATA-1/P1": 4}
    assert resolve_ref("S-OT/P2", proposals) == "S-OT/P2"
    assert resolve_ref("S-OT/P2 (U-EXT-2)", proposals) == "S-OT/P2"
    assert resolve_ref(" s-ot / p2: extraction", proposals) == "S-OT/P2"
    assert resolve_ref("S-PE/P1 (orders M-CLN-1/2, M-GRV-1/2)", proposals) == "S-PE/P1"
    assert resolve_ref("S-PE/P1' (again)", proposals) == "S-PE/P1'"
    assert resolve_ref("S-DATA-1/P1 (hire)", proposals) == "S-DATA-1/P1"
    assert resolve_ref("S-OT/P12", proposals) is None  # another number
    assert resolve_ref("S-CTRL/P2", proposals) is None  # another agent
    assert resolve_ref("S-PM", proposals) is None
    assert canonical_ref("S-PM", proposals) == "S-PM"  # a staff id stays as written
    assert canonical_ref("S-OT/P2 (U-EXT-2)", proposals) == "S-OT/P2"


def _refs_with_text(request: LLMRequest) -> dict[str, Any]:
    """Round 2's decision with refs as models sometimes write them: S-PE's order taken
    with a note after its ref, S-OT's transformer rejected with one."""
    sub = MockLLM()._default_decision(request)
    if request.round != 2:
        return sub
    kept = [i for i in sub["decisions"] if i["proposed_by"] != ["S-OT/P1"]]
    for item in kept:
        item["proposed_by"] = ["S-PE/P1 (orders M-CLEAN-1)"]
    sub["decisions"] = kept
    sub["rejected"] = [{"proposal_ref": "S-OT/P1 (U-PWR-1)", "reason": "Later."}]
    return sub


def test_project_manager_refs_with_extra_text_are_looked_up(tmp_path, config) -> None:
    llm = MockLLM(overrides={(None, None, "decision"): _refs_with_text})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="refs")
    log = DecisionLog.model_validate(store.list_decision_logs("refs", 2)[-1].data)
    assert {tuple(d.proposed_by) for d in log.decisions} == {("S-PE/P1",)}
    rejected = next(r for r in log.rejections if r.by == "project_manager")
    assert rejected.proposed_by == ["S-OT/P1"] and rejected.payload["proposal_ref"] == "S-OT/P1"
    assert rejected.proposal is not None and rejected.proposal.ref == "S-OT/P1"
    assert rejected.action == "order_utility_unit"


def test_backfill_looks_up_refs_saved_with_extra_text(tmp_path, config) -> None:
    """Runs saved before the lookup was robust (run 1) have the refs as written."""
    llm = MockLLM(overrides={(None, None, "decision"): _refs_with_text})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="old")
    rows = tmp_path / "runs" / "old" / "db" / "decisions.jsonl"
    text = rows.read_text(encoding="utf-8")
    assert '"S-PE/P1"' in text and '"S-OT/P1"' in text
    text = text.replace('"S-PE/P1"', '"S-PE/P1 (orders M-CLEAN-1)"')
    text = text.replace('"S-OT/P1"', '"S-OT/P1 (U-PWR-1)"')
    # The round did not find the proposal either, so it saved no action
    saved = '"action":"order_utility_unit","payload":{"proposal_ref"'
    assert saved in text
    rows.write_text(text.replace(saved, '"action":null,"payload":{"proposal_ref"'))
    rebuilt = {log.round: log for log in backfill(store, "old", tmp_path / "runs")}
    order = next(d for d in rebuilt[2].decisions if d.action == "order_machine")
    assert order.proposed_by == ["S-PE/P1"]
    rejected = next(r for r in rebuilt[2].rejections if r.by == "project_manager")
    assert rejected.proposed_by == ["S-OT/P1"] and rejected.payload["proposal_ref"] == "S-OT/P1"
    assert rejected.proposal is not None and rejected.proposal.title
    assert rejected.action == "order_utility_unit"


# ---------------------------------------------------------------------- reserves


def test_the_log_keeps_the_controllers_open_reserves(run19) -> None:
    _, store, _ = run19
    rows = {r.round: DecisionLog.model_validate(r.data) for r in store.list_decision_logs("r19")}
    by_id = {x.id: x for x in rows[2].reserves}
    machine = by_id["M-CLEAN-1"]
    assert machine.kind == "machine" and machine.confidence == "medium"
    assert machine.share == 0.15 and machine.reserve_eur == 850_000 * 0.15
    assert by_id["U-PWR-1"].kind == "utility"
    assert rows[1].reserves == []  # nothing ordered yet
    record = store.get_round("r19", 2)
    assert sum(x.reserve_eur for x in rows[2].reserves) == pytest.approx(record.reserve_eur)
    # Released once the price is final (delivery, or readiness for supply units)
    assert not any(x.id == "M-CLEAN-1" for x in rows[19].reserves)


# ---------------------------------------------------------------------- the retro


def test_retros_follow_the_rounds_where_a_campaign_is_final() -> None:
    assert retro_rounds() == {1: 19, 2: 31, 3: 38}
    assert retro_campaign(19) == 1 and retro_campaign(38) == 3
    assert retro_campaign(14) is None and retro_campaign(20) is None


def test_retro_points_are_capped_in_turn() -> None:
    sub = RetroSubmission(
        went_well=[f"w{i}" for i in range(5)],
        do_differently=[f"d{i}" for i in range(5)],
        learned=["l0", "l1"],
    )
    capped, dropped = cap_points(sub, 10)
    assert dropped == 2
    assert capped.learned == ["l0", "l1"]
    assert capped.went_well == ["w0", "w1", "w2", "w3"]
    assert capped.do_differently == ["d0", "d1", "d2", "d3"]


def test_campaign_retro_after_round_19(run19) -> None:
    runs, store, llm = run19
    assert [r.round for r in llm.requests if r.stage == "retro"] == [19]
    retro = _requests(llm, "retro", 19)[0]
    assert retro.agent_id == "S-PM" and retro.model == "claude-sonnet-5-5"
    task = _task(retro)
    assert "round 19" in task and '"round 1"' in task and "applied: order_machine" in task
    assert '"industry45": "0/7: none met"' in task  # legacy runs all campaign 1

    text = (runs / "r19" / "log" / "retro_campaign_1.md").read_text()
    assert text.startswith("# Kampagne-retro: kampagne 1 (efter runde 19)")
    assert "## Lært om fabrikken\n\n- (da) Mock: legacy pelleting runs at about 1 raw t/h." in text
    assert "`log/retro_campaign_1.md`" in (runs / "r19" / "log" / "round_19.md").read_text()

    row = store.list_decision_logs("r19", 19)[0].data["retro"]
    assert row["campaign"] == 1 and row["file"] == "log/retro_campaign_1.md"
    assert row["went_well"][0]["translated"] == "(da) Mock: campaign 1 pelleted on time."
    assert store.list_decision_logs("r19", 18)[0].data["retro"] is None


def test_retro_lessons_go_into_the_notebook(run19) -> None:
    _, store, _ = run19
    notebook = Notebook.model_validate(store.get_round("r19", 19).notebook)
    assert notebook.lessons == [
        "C1 learned: Mock: legacy pelleting runs at about 1 raw t/h.",
        "C1 do differently: Mock: order utilities a month earlier.",
    ]
    assert Notebook.model_validate(store.get_round("r19", 18).notebook).lessons == []
    text = notebook_text(notebook)
    assert "### Lessons from earlier campaigns" in text and "C1 learned:" in text


def test_lessons_keep_the_new_ones_and_compress_the_older() -> None:
    older = [f"C1 learned: {i}" for i in range(8)]
    new = [f"C2 learned: {i}" for i in range(4)]
    assert next_lessons(older[:6], new, 10, None) == [*older[:6], *new]
    assert next_lessons(older, new, 10, ["C1: merged a", "C1: merged b"]) == [
        "C1: merged a",
        "C1: merged b",
        *new,
    ]
    # Without a compressed list (the summarizer failed): the newest older ones stay.
    assert next_lessons(older, new, 10, None) == [*older[-6:], *new]
    assert next_lessons(older, new * 3, 10, None) == (new * 3)[:10]


def test_retro_is_skipped_with_a_note_when_the_budget_is_used(config: AgentConfig) -> None:
    caller = AgentCaller(
        run_id="t",
        round_=19,
        config=config,
        llm=MockLLM(),
        budget=BudgetGuard(0.0001, 0.0001),
        registry=SourceRegistry(),
        spec_text="",
        briefing="",
    )
    notes: list[str] = []
    pm = Agent("S-PM", StaffRole.PROJECT_MANAGER)
    assert write_retro(caller, pm, 1, 19, "{}", notes) is None
    assert notes == ["campaign 1 retro skipped: the budget is used up"]
    assert write_retro(caller, None, 1, 19, "{}", notes) is None
    assert notes[-1] == "campaign 1 retro: no project manager employed"


def test_month_log_call_has_room_for_the_translations(run19) -> None:
    _, _, llm = run19
    log_call = _requests(llm, "log", 2)[0]
    assert log_call.max_tokens == 16000
    material = log_call.meta["material"]
    assert material["last_round_review"]["expected"]
    assert any("controller" in d and "alternatives" in d for d in material["decisions"])
