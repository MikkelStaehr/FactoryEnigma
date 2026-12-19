"""The whole loop on the mock LLM: rounds, roles, decisions, logs and storage."""

from __future__ import annotations

from typing import Any

from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MOCK_URL, MockLLM
from ubs_agents.llm.types import LLMRequest

from .conftest import DA_HEADINGS, SCENARIO, make_orchestrator, scenario_with_staff


def agents_in_round(store, run_id: str, round_: int) -> set[str]:
    return {m.agent_id for m in store.list_messages(run_id, round_)}


def test_three_rounds_end_to_end(tmp_path, config: AgentConfig) -> None:
    orchestrator, store, _ = make_orchestrator(tmp_path, config)
    run = orchestrator.start(SCENARIO, rounds=3, seed=1, max_usd=20, run_id="e2e")

    assert run.status == "completed"
    assert run.last_completed_round == 3
    assert 0 < run.spent_usd < 1

    # Every round has a log with all sections, and rows in every table.
    for r in (1, 2, 3):
        log = (tmp_path / "runs" / "e2e" / "log" / f"round_{r:02d}.md").read_text()
        assert all(heading in log for heading in DA_HEADINGS), r
        assert {e.section for e in store.list_log_entries("e2e", r)} >= {
            "decisions",
            "rejected",
            "questions",
            "disagreements",
            "sources",
            "estimates",
            "staff",
            "report",
            "costs",
        }
        assert store.get_report("e2e", r) is not None
        assert store.get_round("e2e", r) is not None
    assert store.list_sources("e2e")[0].url == MOCK_URL
    assert "cleaner capacity" in store.list_sources("e2e")[0].used_for

    # The decisions reached the simulator.
    state = store.load_state("e2e", 3)
    assert {s.id for s in state.staff} >= {"S-DATA-1"}
    assert [m.id for m in state.machines] == ["M-CLEAN-1"]
    assert [u.id for u in state.utilities.units] == ["U-PWR-1"]
    assert state.intake_cutoff_days(1) == 40
    applied = [d for d in store.list_decisions("e2e") if d.status == "applied"]
    assert len(applied) == 7

    # Round 1 log: the cited source and the hire.
    log_1 = (tmp_path / "runs" / "e2e" / "log" / "round_01.md").read_text()
    assert MOCK_URL in log_1
    assert "Ansat: S-DATA-1" in log_1

    # Round 3 is light: only the project manager and the summarizer.
    assert store.get_round("e2e", 3).mode == "light"
    assert agents_in_round(store, "e2e", 3) <= {"S-PM", "summarizer"}


def test_log_language_is_configurable(tmp_path, config: AgentConfig) -> None:
    config.log_language = "en"
    orchestrator, _, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="en")
    log = (tmp_path / "runs" / "en" / "log" / "round_01.md").read_text()
    for heading in (
        "## Decisions",
        "## Rejected decisions",
        "## Open questions",
        "## Disagreements",
        "## Sources",
        "## Estimates",
        "## Staff",
        "## Round report",
        "## Costs",
    ):
        assert heading in log


def test_only_employed_roles_take_part(tmp_path, config: AgentConfig) -> None:
    orchestrator, store, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="roles")
    core = {"S-PM", "S-PE", "S-OT", "S-CTRL"}
    assert agents_in_round(store, "roles", 1) - {"summarizer"} == core
    # The data/ML developer hired in round 1 takes part from round 2.
    assert agents_in_round(store, "roles", 2) - {"summarizer"} == core | {"S-DATA-1"}


def test_risk_manager_challenges_the_largest_proposals(tmp_path, config: AgentConfig) -> None:
    risk = {
        "id": "S-RISK",
        "role": "risk_manager",
        "wage_class": "management",
        "hourly_rate_dkk": 500,
        "hired_round": 1,
    }
    scenario = scenario_with_staff(tmp_path, add=[risk])
    orchestrator, _store, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(scenario, rounds=1, seed=1, max_usd=20, run_id="risk")
    [request] = [r for r in llm.requests if r.stage == "risk"]
    assert request.agent_id == "S-RISK"
    assert request.meta["challenged_refs"][0] == "S-PM/P1"  # the hire commits the most
    log = (tmp_path / "runs" / "risk" / "log" / "round_01.md").read_text()
    assert "Uenigheder" in log


def test_consultant_is_an_agent_with_a_token_cap(tmp_path, config: AgentConfig) -> None:
    consultant = {
        "id": "S-CONS-1",
        "role": "consultant",
        "wage_class": "consultant",
        "hourly_rate_dkk": 2000,
        "hired_round": 1,
        "hours_per_month": 2,
        "specialty": "pelleting lines",
    }
    operator = {
        "id": "S-OP-1",
        "role": "operator",
        "wage_class": "blue_collar",
        "hourly_rate_dkk": 240,
        "hired_round": 1,
    }
    scenario = scenario_with_staff(tmp_path, add=[consultant, operator])
    orchestrator, store, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(scenario, rounds=1, seed=1, max_usd=20, run_id="cons")
    requests = [r for r in llm.requests if r.agent_id == "S-CONS-1"]
    assert requests and all(r.max_tokens == 3000 for r in requests)  # 2 h x 1,500
    assert "pelleting lines" in requests[0].system[1]
    assert "S-OP-1" not in agents_in_round(store, "cons", 1)  # operators are crews
    log = (tmp_path / "runs" / "cons" / "log" / "round_01.md").read_text()
    assert "Konsulenttimer: S-CONS-1 (pelleting lines) 2 h" in log


def test_decision_errors_are_sent_back_for_one_retry(tmp_path, config: AgentConfig) -> None:
    too_late = {
        "decisions": [
            {
                "decision": {"action": "schedule_removal", "stage": "coating", "removal_round": 25},
                "proposed_by": ["S-PE/P1"],
                "rationale": "x",
            }
        ]
    }
    fixed = {
        "decisions": [
            {
                "decision": {"action": "schedule_removal", "stage": "coating", "removal_round": 18},
                "proposed_by": ["S-PE/P1"],
                "rationale": "x",
            }
        ]
    }
    llm = MockLLM(overrides={(1, "S-PM", "decision"): [too_late, fixed]})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="retry")

    retry = [r for r in llm.requests if r.stage == "decision" and r.attempt == 2]
    assert len(retry) == 1
    feedback = retry[0].messages[-1]["content"][0]
    assert feedback["type"] == "tool_result" and feedback["is_error"]
    assert "must be removed by round 19" in feedback["content"]
    state = store.load_state("retry", 1)
    assert (
        next(s for s in state.process_steps if s.stage.value == "coating").legacy.removal_round
        == 18
    )


def test_still_invalid_decisions_are_dropped_and_logged(tmp_path, config: AgentConfig) -> None:
    bad = {
        "decisions": [
            {
                "decision": {"action": "schedule_removal", "stage": "coating", "removal_round": 25},
                "proposed_by": ["S-PE/P1"],
                "rationale": "too late",
            },
            {
                "decision": {"action": "set_intake_cutoff", "campaign": 1, "days_before_end": 30},
                "proposed_by": ["S-PM"],
                "rationale": "fine",
            },
        ]
    }
    llm = MockLLM(overrides={(1, "S-PM", "decision"): bad})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="drop")
    statuses = {d.action: d.status for d in store.list_decisions("drop", 1)}
    assert statuses == {
        "schedule_removal": "rejected_by_validation",
        "set_intake_cutoff": "applied",
    }
    log = (tmp_path / "runs" / "drop" / "log" / "round_01.md").read_text()
    assert "| validering | schedule_removal |" in log


def test_schema_errors_are_retried(tmp_path, config: AgentConfig) -> None:
    llm = MockLLM(
        overrides={(1, "S-PM", "decision"): [{"decisions": "not a list"}, {"decisions": []}]}
    )
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    run = orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="schema")
    assert run.status == "completed"
    errors = [m for m in store.list_messages("schema", 1) if m.content.get("errors")]
    assert errors and "decisions" in errors[0].content["errors"][0]


def _invented(request: LLMRequest) -> dict[str, Any]:
    return {
        "proposals": [
            {
                "id": "P1",
                "title": "Spec from a datasheet nobody fetched",
                "decisions": [],
                "rationale": "x",
                "figures": [
                    {"name": "capacity", "value": 9, "source_url": "https://made-up.example/x"}
                ],
            }
        ]
    }


def test_invented_sources_are_rejected(tmp_path, config: AgentConfig) -> None:
    llm = MockLLM(overrides={(1, "S-OT", "proposals"): _invented})
    orchestrator, _store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="invented")
    retry = [r for r in llm.requests if r.agent_id == "S-OT" and r.attempt == 2]
    assert retry and "was not retrieved" in retry[0].messages[-1]["content"][0]["content"]
    log = (tmp_path / "runs" / "invented" / "log" / "round_01.md").read_text()
    assert "made-up.example" not in log.split("## Noter")[0]  # never shown as a source
    assert "proposals from S-OT dropped" in log


def test_controller_must_approve_spending(tmp_path, config: AgentConfig) -> None:
    def reject_hires(request: LLMRequest) -> dict[str, Any]:
        return {
            "items": [
                {"index": i, "approve": False, "reason": "No budget for more staff."}
                for i in request.meta["spending"]
            ]
        }

    llm = MockLLM(overrides={(1, "S-CTRL", "review"): reject_hires})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="ctrl")
    statuses = {d.action: d.status for d in store.list_decisions("ctrl", 1)}
    assert statuses["hire"] == "rejected_by_controller"
    assert statuses["schedule_removal"] == "applied"
    assert "S-DATA-1" not in {s.id for s in store.load_state("ctrl", 1).staff}


def test_without_a_controller_nothing_that_costs_money_passes(tmp_path, config) -> None:
    scenario = scenario_with_staff(tmp_path, remove=["S-CTRL"])
    orchestrator, store, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(scenario, rounds=1, seed=1, max_usd=20, run_id="noctrl")
    hire = next(d for d in store.list_decisions("noctrl", 1) if d.action == "hire")
    assert hire.status == "rejected_by_controller"
    assert "no controller" in hire.reason


def test_spec_cache_is_never_shared_between_mock_and_real(tmp_path, config) -> None:
    orchestrator, _, _ = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="m1")
    cached = list((tmp_path / "runs" / "_cache").glob("spec_*.md"))
    assert [p.name.split("_")[1] for p in cached] == ["mock"]

    class OtherClient(MockLLM):
        cache_namespace = "anthropic"

    other = OtherClient()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, other)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="m2")
    assert any(r.stage == "spec" for r in other.requests)  # did not reuse the mock's text


def test_danish_log_uses_ubs_terms(tmp_path, config) -> None:
    orchestrator, _, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="terms")
    [log_request] = [r for r in llm.requests if r.stage == "log"]
    assert "rensning/kalibrering" in log_request.messages[0]["content"][-1]["text"]


# ------------------------------------------------------------------ research tasks


def test_project_manager_hands_out_research_tasks(tmp_path, config: AgentConfig) -> None:
    orchestrator, _store, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="research")
    [plan] = [r for r in llm.requests if r.stage == "research_plan"]
    assert plan.agent_id == "S-PM"
    assert "no machine spec in the catalog for cleaning_calibration" in plan.meta["gaps"]
    pe = next(r for r in llm.requests if r.stage == "proposals" and r.agent_id == "S-PE")
    assert "Research tasks assigned to you" in pe.messages[0]["content"][-1]["text"]
    log = (tmp_path / "runs" / "research" / "log" / "round_01.md").read_text()
    research = log.split("## Research")[1].split("## ")[0]
    assert "| R1 | S-PE |" in research and "| fundet |" in research
    assert MOCK_URL in research


def test_a_task_without_a_search_is_retried_then_marked_not_done(tmp_path, config) -> None:
    def no_sources(request: LLMRequest) -> dict[str, Any]:
        return {
            "research": [
                {"task_id": t["id"], "findings": "From memory."} for t in request.meta["tasks"]
            ],
            "proposals": [],
        }

    llm = MockLLM(overrides={(1, "S-PE", "proposals"): no_sources}, no_search={"S-PE"})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="nosearch")
    retry = [r for r in llm.requests if r.agent_id == "S-PE" and r.attempt == 2]
    feedback = retry[0].messages[-1]["content"][0]["content"]
    assert "use web_search at least once" in feedback
    log = (tmp_path / "runs" / "nosearch" / "log" / "round_01.md").read_text()
    assert "| R1 | S-PE |" in log and "| ikke udført |" in log


def test_project_manager_cannot_challenge_own_proposal(tmp_path, config) -> None:
    own = {"challenges": [{"to_agent": "S-PM", "proposal_ref": "S-PM/P1", "question": "?"}]}
    other = {"challenges": [{"to_agent": "S-PE", "proposal_ref": "S-PE/P1", "question": "?"}]}
    llm = MockLLM(overrides={(1, "S-PM", "discussion"): [own, other]})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="self")
    retry = [r for r in llm.requests if r.stage == "discussion" and r.attempt == 2]
    assert "cannot challenge your own proposal" in retry[0].messages[-1]["content"][0]["content"]
    replies = [r for r in llm.requests if r.stage == "replies"]
    assert [r.agent_id for r in replies] == ["S-PE"]


# ------------------------------------------------------------------ month log content


def test_log_questions_are_capped_deduplicated_and_translated(tmp_path, config) -> None:
    many = [f"Question {i}?" for i in range(10)] + ["question 1?", "QUESTION 2?"]

    def story(request: LLMRequest) -> dict[str, Any]:
        material = request.meta["material"]
        return {
            "questions": many,
            "ubs_questions": ["Hvad måler UBS' 3.300 t?", "hvad måler ubs' 3.300 t?"],
            "decision_rationales": [
                {"index": d["index"], "text": "Oversat begrundelse."} for d in material["decisions"]
            ],
            "estimate_rationales": [
                {"index": e["index"], "text": "Oversat estimat."} for e in material["estimates"]
            ],
        }

    llm = MockLLM(overrides={(1, None, "log"): story})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="cap")
    log = (tmp_path / "runs" / "cap" / "log" / "round_01.md").read_text()
    questions = log.split("## Undringer og åbne spørgsmål")[1].split("## ")[0]
    lines = [line for line in questions.splitlines() if line.startswith("- ")]
    assert len(lines) == 8 and len({line.lower() for line in lines}) == 8
    retry = [r for r in llm.requests if r.stage == "log" and r.attempt == 2]
    assert "at most 8 questions" in retry[0].messages[-1]["content"][0]["content"]
    assert "Oversat begrundelse." in log.split("## Beslutninger")[1].split("## ")[0]
    assert "Oversat estimat." in log.split("## Estimater")[1]
    ubs = log.split("## Spørgsmål til UBS")[1].split("## ")[0]
    assert ubs.count("3.300 t") == 1
    assert "Nye spørgsmål tilføjet til questions_for_ubs.md: 1." in ubs


def test_ubs_questions_are_kept_in_a_running_file(tmp_path, config) -> None:
    questions = tmp_path / "questions_for_ubs.md"
    questions.write_text(
        "# Spørgsmål til UBS\n\n## Åbne\n\nIngen er registreret her endnu.\n\n## Besvaret\n\n"
        "| Spørgsmål | Svar | Kilde | Dato | I SPEC |\n|---|---|---|---|---|\n"
        "| Hvad er råvarens værdi pr. ton? | 1.000.000 DKK/t | UBS | 2026-12-19 | x |\n",
        encoding="utf-8",
    )
    asked = {"ubs_questions": ["Hvad er råvarens værdi pr. ton?", "Hvor høj er hallen?"]}
    llm = MockLLM(overrides={(None, None, "log"): asked})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.questions_file = questions
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="ubs")
    text = questions.read_text(encoding="utf-8")
    assert "Ingen er registreret her endnu." not in text
    assert text.count("Hvor høj er hallen?") == 1  # added once, not again in round 2
    assert text.count("Hvad er råvarens værdi pr. ton?") == 1  # answered: not reopened
    assert "| Hvor høj er hallen? | team | 1 | `ubs` |" in text


def test_spec_compression_has_room_and_a_short_target(tmp_path, config) -> None:
    orchestrator, _, llm = make_orchestrator(tmp_path, config)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="spec")
    [spec] = [r for r in llm.requests if r.stage == "spec"]
    assert spec.max_tokens == config.limits.spec_max_tokens == 16000
    assert "Stay under 1,200 words" in spec.messages[0]["content"][-1]["text"]
