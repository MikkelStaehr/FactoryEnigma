"""The controller's review (deadlines, no source judgement, Sonnet) and the steering
committee for orders it rejects at slack 0 or below."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from ubs_agents import steering
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import CLEANER_SPEC, MockLLM
from ubs_agents.llm.types import LLMRequest
from ubs_agents.orchestrator import Orchestrator
from ubs_agents.stages import Escalation
from ubs_agents.store.jsonstore import JsonStore
from ubs_sim.enums import StaffRole

from .conftest import SCENARIO

RUN = "steer"


def _spec(lead: float) -> dict[str, Any]:
    return {
        **CLEANER_SPEC,
        "id": "SPEC-SLOW",
        "lead_time_months": {
            "value": lead,
            "estimate": "Integrator line",
            "interval": [lead - 2, lead + 4],
            "confidence": "low",
        },
    }


def _decision(lead: float) -> dict[str, Any]:
    """The project manager orders a cleaner; with 18 months' lead it is late for C2."""
    items = [
        {"action": "schedule_removal", "stage": "cleaning_calibration", "removal_round": 15},
        {"action": "add_machine_spec", "spec": _spec(lead)},
        {
            "action": "add_line",
            "stage": "cleaning_calibration",
            "line": {"id": "L-CLN-1", "name": "1"},
        },
        {
            "action": "order_machine",
            "machine_id": "M-SLOW-1",
            "spec_id": "SPEC-SLOW",
            "zone_id": "Z-WH",
            "line_id": "L-CLN-1",
        },
    ]
    return {
        "decisions": [
            {"decision": d, "proposed_by": ["S-PE/P1"], "rationale": "Needed for C2 capacity."}
            for d in items
        ]
    }


def _reject_all(request: LLMRequest) -> dict[str, Any]:
    return {
        "items": [
            {"index": i, "approve": False, "reason": "No datasheet for the capacity."}
            for i in request.meta["spending"]
        ]
    }


def _run(tmp_path: Path, config: AgentConfig, lead: float, steer: Any) -> tuple[MockLLM, Any, str]:
    llm = MockLLM(
        overrides={(1, None, "decision"): _decision(lead), (1, None, "review"): _reject_all}
    )
    store = JsonStore(tmp_path / "runs")
    orchestrator = Orchestrator(
        config=config, llm=llm, store=store, runs_dir=tmp_path / "runs", steering=steer
    )
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id=RUN)
    log = (tmp_path / "runs" / RUN / "log" / "round_01.md").read_text()
    return llm, store, log


def _section(log: str, heading: str) -> str:
    return log.split(f"## {heading}")[1].split("\n## ")[0]


def test_the_review_sees_deadlines_not_sources_on_sonnet(tmp_path, config) -> None:
    llm, _, _ = _run(tmp_path, config, 18, None)
    review = next(r for r in llm.requests if r.stage == "review")
    task = str(review.messages)
    assert "Do not judge sources" in task and "known facts in the briefing are settled" in task
    assert "deadline: needed by r20 (C2 starts); last order round none; slack -1" in task
    assert review.model == "claude-sonnet-5-5"  # the controller's other calls stay on Haiku
    assert config.model_for(StaffRole.CONTROLLER, "proposals") == "claude-haiku-5-5"


def test_the_steering_committee_can_approve(tmp_path, config) -> None:
    asked: list[Escalation] = []

    def approve(esc: Escalation, run_id: str) -> steering.Answer:
        asked.append(esc)
        return "approve", "C2 cannot wait; order on the estimate."

    _, store, log = _run(tmp_path, config, 18, approve)
    [esc] = asked
    assert esc.key == "r01-M-SLOW-1" and esc.deadline.slack == -1
    assert esc.controller_reason == "No datasheet for the capacity."
    rows = {d.action: d.status for d in store.list_decisions(RUN)}
    assert rows["order_machine"] == "applied"  # back in the list, in its place
    state = store.load_state(RUN, 1)
    assert [m.id for m in state.machines] == ["M-SLOW-1"]
    section = _section(log, "Styregruppen")
    assert "godkendt" in section and "C2 cannot wait" in section
    assert "luft -1 runde(r)" in section and "(da) No datasheet" in section
    assert "order_machine" not in _section(log, "Afviste beslutninger")


def test_the_steering_committee_can_reject(tmp_path, config) -> None:
    _, store, log = _run(tmp_path, config, 18, lambda e, r: ("reject", "Wait for C3."))
    rows = {d.action: d.status for d in store.list_decisions(RUN)}
    assert rows["order_machine"] == "rejected_by_controller"
    section = _section(log, "Styregruppen")
    assert "afvist" in section and "Wait for C3." in section


def test_without_escalation_the_controller_stands(tmp_path, config) -> None:
    _, store, log = _run(tmp_path, config, 18, None)
    rows = {d.action: d.status for d in store.list_decisions(RUN)}
    assert rows["order_machine"] == "rejected_by_controller"
    assert "ikke forelagt (--no-escalation)" in _section(log, "Styregruppen")


def test_no_escalation_while_there_is_slack(tmp_path, config) -> None:
    asked: list[Escalation] = []
    _, _, log = _run(tmp_path, config, 4, lambda e, r: asked.append(e) or ("approve", ""))
    assert asked == []
    assert _section(log, "Styregruppen").strip() == "Ingen."


def test_a_run_without_a_terminal_waits_for_ubs_agents_steer(
    tmp_path, config, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = tmp_path / "runs"
    original = steering.wait_for_answer
    monkeypatch.setattr(
        steering,
        "wait_for_answer",
        lambda q, timeout=None, terminal=False: original(q, poll_seconds=0.05, timeout=20),
    )

    def answer_when_asked() -> None:
        for _ in range(400):
            if steering.pending(runs, RUN):
                steering.answer(runs, RUN, "godkend", "Styregruppen godkender.")
                return
            time.sleep(0.05)

    helper = threading.Thread(target=answer_when_asked)
    helper.start()
    told: list[str] = []
    asker = steering.terminal_steering(runs, 60, notify=lambda title, text: told.append(text))
    _, store, log = _run(tmp_path, config, 18, asker)
    helper.join()
    assert told == [
        "r01-M-SLOW-1 venter på dit svar. Uden svar inden for 60 min. står controllerens afvisning."
    ]
    question = runs / RUN / "steering" / "r01-M-SLOW-1.json"
    assert question.exists() and "STYREGRUPPEN" in question.read_text()
    assert "Styregruppen godkender." in _section(log, "Styregruppen")
    assert {d.action: d.status for d in store.list_decisions(RUN)}["order_machine"] == "applied"


def test_steer_needs_a_waiting_question(tmp_path) -> None:
    with pytest.raises(LookupError):
        steering.answer(tmp_path, "none", "godkend", "x")
    with pytest.raises(ValueError):
        steering.answer(tmp_path, "none", "måske", "x")


def test_an_unanswered_question_lets_the_controller_stand(tmp_path, config) -> None:
    """--steer-timeout: without an answer in time the controller's rejection stands, the
    logs say so, and a later answer is refused."""
    runs = tmp_path / "runs"
    told: list[str] = []
    asker = steering.terminal_steering(runs, 0.001, notify=lambda t, m: told.append(t))
    _, store, log = _run(tmp_path, config, 18, asker)
    assert told == [f"Styregruppen: kørsel {RUN}"]
    assert (runs / RUN / "steering" / "r01-M-SLOW-1.timeout.json").exists()
    assert {d.action: d.status for d in store.list_decisions(RUN)}["order_machine"] == (
        "rejected_by_controller"
    )
    section = _section(log, "Styregruppen")
    assert "ikke besvaret inden for tidsgrænsen: controllerens afvisning står" in section
    assert "Ikke besvaret inden for 0.001 min." in section
    [row] = store.list_decision_logs(RUN, 1)
    [entry] = row.data["steering"]
    assert entry["timed_out"] and entry["answer"] == "reject"
    assert steering.pending(runs, RUN) == []
    with pytest.raises(LookupError, match="for sent: r01-M-SLOW-1 gik over tidsgrænsen"):
        steering.answer(runs, RUN, "godkend", "Nu svarer jeg.")


def test_steer_timeout_on_the_command_line(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ubs_agents import cli

    seen: list[float | None] = []
    monkeypatch.setattr(
        cli, "terminal_steering", lambda runs_dir, minutes: seen.append(minutes) or None
    )
    args = ["run", str(SCENARIO), "--rounds", "1", "--max-usd", "20", "--mock"]
    runs = ["--runs-dir", str(tmp_path / "runs")]
    assert cli.main([*args, *runs, "--steer-timeout", "15", "--run-id", "a"]) == 0
    assert cli.main([*args, *runs, "--run-id", "b"]) == 0
    assert seen == [15.0, 60]  # the flag, then the config's default
