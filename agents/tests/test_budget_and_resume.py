"""Hard USD limits: a clean stop, a saved state, and resume from the last round."""

from __future__ import annotations

import pytest

from ubs_agents.budget import BudgetExceeded, BudgetGuard
from ubs_agents.config import AgentConfig

from .conftest import SCENARIO, make_orchestrator


def test_budget_guard() -> None:
    guard = BudgetGuard(max_run_usd=1.0, max_round_usd=0.5)
    guard.check(0.4)
    guard.charge(0.4)
    with pytest.raises(BudgetExceeded) as exc:
        guard.check(0.2)  # fits the run, not the round
    assert exc.value.scope == "round"
    guard.start_round()
    guard.check(0.2, reserve=0.3)
    with pytest.raises(BudgetExceeded):
        guard.check(0.3, reserve=0.3)  # the reserve is kept free
    guard.charge(0.5)
    with pytest.raises(BudgetExceeded) as exc:
        guard.check(0.2)
    assert exc.value.scope == "run"


def test_run_stops_between_rounds_when_a_round_may_not_fit(tmp_path, lean_config) -> None:
    """Less left than one round's cap: the run stops before the round, so nothing is paid
    for a round it could not finish; resume continues with a new cap."""
    # What round 1 costs, measured on a separate run.
    probe, _, _ = make_orchestrator(tmp_path / "probe", lean_config)
    round_1 = probe.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="probe").spent_usd
    cap = lean_config.limits.max_usd_per_round

    orchestrator, store, _ = make_orchestrator(tmp_path, lean_config)
    run = orchestrator.start(SCENARIO, rounds=3, seed=1, max_usd=round_1 + cap - 0.01, run_id="cap")
    assert run.status == "budget_exhausted"
    assert run.last_completed_round == 1
    assert (
        run.note.startswith("stopped before round 2:") and "less than one round's cap" in run.note
    )
    assert run.spent_usd == pytest.approx(round_1)
    assert (tmp_path / "runs" / "cap" / "log" / "round_01.md").exists()
    assert store.load_state("cap", 1).current_round == 2  # saved after round 1
    assert not store.list_messages("cap", 2)  # nothing paid for round 2

    resumed = orchestrator.resume("cap", max_usd=20, rounds=None)
    assert resumed.status == "completed"
    assert resumed.last_completed_round == 3
    assert resumed.spent_usd > run.spent_usd
    assert store.load_state("cap", 3).current_round == 4
    assert store.get_run("cap").status == "completed"


def test_stop_before_the_first_round_and_resume(tmp_path, config: AgentConfig) -> None:
    orchestrator, _store, _ = make_orchestrator(tmp_path, config)
    run = orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=0.05, run_id="tiny")
    assert run.status == "budget_exhausted"
    assert run.last_completed_round is None
    resumed = orchestrator.resume("tiny", max_usd=20, rounds=None)
    assert resumed.status == "completed" and resumed.last_completed_round == 1


def test_round_budget_skips_optional_stages_but_decides(tmp_path, lean_config) -> None:
    # Mock calls cost ~$0.007 with worst cases ~$0.013-0.022: the cap fits one proposal
    # call plus the reserve, and the reserve keeps the decision and review affordable.
    lean_config.limits.max_usd_per_round = 0.04
    lean_config.limits.decision_reserve_usd = 0.015
    lean_config.limits.discussion_reserve_usd = 0.0
    lean_config.limits.review_reserve_usd = 0.0
    orchestrator, store, llm = make_orchestrator(tmp_path, lean_config)
    run = orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="round")
    assert run.status == "completed"
    log = (tmp_path / "runs" / "round" / "log" / "round_01.md").read_text()
    assert "research stopped before" in log
    assert any(r.stage == "decision" for r in llm.requests)
    round_cost = store.get_round("round", 1).cost_usd
    spec_cost = sum(m.cost_usd for m in store.list_messages("round", 1) if m.stage == "spec")
    assert round_cost - spec_cost <= 0.04 + 1e-9
