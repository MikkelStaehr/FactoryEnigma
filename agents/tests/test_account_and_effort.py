"""The run stops when the API refuses the account, and resumes like after a budget stop;
effort can be set per role and stage."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from ubs_agents.cli import _print_run
from ubs_agents.config import AgentConfig
from ubs_agents.llm.anthropic_client import AnthropicLLM, account_block_reason
from ubs_agents.llm.mock import MockLLM
from ubs_agents.llm.types import AccountBlocked, LLMError, LLMRequest
from ubs_agents.store.records import RunRecord
from ubs_sim.enums import StaffRole

from .conftest import SCENARIO, make_orchestrator
from .test_parts import request

LIMIT = (
    "You have reached your specified API usage limits. You will regain access on "
    "2027-01-01 at 00:00 UTC."
)

# ------------------------------------------------------------------ which errors


@pytest.mark.parametrize(
    ("status", "message", "blocked"),
    [
        (400, LIMIT, True),
        (400, "Your credit balance is too low to access the Anthropic API.", True),
        (401, "invalid x-api-key", True),
        (403, "Your API key does not have permission to use the specified resource.", True),
        (429, "You have exceeded your monthly quota.", True),
        (429, "Number of request tokens has exceeded your per-minute rate limit.", False),
        (400, "messages.0.content: Field required", False),
        (500, "Internal server error", False),
        (529, "Overloaded", False),
    ],
)
def test_which_refusals_are_the_accounts(status: int, message: str, blocked: bool) -> None:
    assert (account_block_reason(status, message) is not None) is blocked


def _sdk_error(cls: type[anthropic.APIStatusError], status: int, message: str) -> Exception:
    response = httpx2.Response(
        status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    )
    return cls(message, response=response, body=None)


def _client_raising(error: Exception) -> Any:
    def create(**_: Any) -> Any:
        raise error

    messages = SimpleNamespace(create=create)
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))


def test_the_client_raises_account_blocked_only_for_the_account(config: AgentConfig) -> None:
    blocked = AnthropicLLM(
        config, _client_raising(_sdk_error(anthropic.BadRequestError, 400, LIMIT))
    )
    with pytest.raises(AccountBlocked, match="usage limit"):
        blocked.complete(request())
    other = AnthropicLLM(
        config, _client_raising(_sdk_error(anthropic.BadRequestError, 400, "bad schema"))
    )
    with pytest.raises(LLMError) as caught:
        other.complete(request())
    assert not isinstance(caught.value, AccountBlocked)


# ------------------------------------------------------------------ the run stops


def _refuse(_: LLMRequest) -> dict[str, Any]:
    raise AccountBlocked(f"the API refuses the account: {LIMIT}")


@pytest.mark.parametrize("stage", ["proposals", "log"])
def test_a_refused_account_stops_the_run_after_the_last_good_round(
    tmp_path, config: AgentConfig, stage: str
) -> None:
    key = (2, "S-PE", "proposals") if stage == "proposals" else (2, None, "log")
    llm = MockLLM(overrides={key: _refuse})
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    run = orchestrator.start(SCENARIO, rounds=3, seed=1, max_usd=20, run_id="blocked")

    assert run.status == "account_blocked"
    assert run.last_completed_round == 1
    assert "usage limits" in (run.note or "")
    run_dir = tmp_path / "runs" / "blocked"
    # Round 2 was neither finished nor simulated; round 3 never started.
    assert sorted(p.name for p in (run_dir / "log").iterdir()) == ["round_01.md"]
    assert sorted(p.name for p in (run_dir / "state").iterdir()) == ["after_round_01.json"]
    assert store.get_round("blocked", 2) is None
    assert store.get_report("blocked", 2) is None
    # Its paid calls and the refused call are recorded; nothing was called after it.
    round_2 = store.list_messages("blocked", 2)
    refused = [m for m in round_2 if m.content.get("account_blocked")]
    assert len(refused) == 1 and refused[0].stage == stage and refused[0].cost_usd == 0
    assert round_2[-1].content.get("account_blocked")  # the last call of the run
    assert store.list_messages("blocked", 3) == []
    assert run.spent_usd == pytest.approx(sum(m.cost_usd for m in store.list_messages("blocked")))

    # Same resume as after a budget stop: it continues with round 2.
    resumed_orchestrator, _, _ = make_orchestrator(tmp_path, config, MockLLM())
    resumed = resumed_orchestrator.resume("blocked", None, None)
    assert resumed.status == "completed" and resumed.last_completed_round == 3
    assert (run_dir / "log" / "round_02.md").exists()
    assert store.get_round("blocked", 2) is not None


def test_the_command_line_says_how_to_go_on(capsys, tmp_path) -> None:
    run = RunRecord(
        id="r1",
        scenario="s.yaml",
        seed=1,
        status="account_blocked",
        max_usd=6,
        target_rounds=3,
        start_round=1,
        last_completed_round=1,
        log_language="da",
        config={},
        note=f"the API refuses the account: {LIMIT}",
    )
    _print_run(run, tmp_path)
    out = capsys.readouterr().out
    assert "account_blocked" in out and "ubs-agents resume r1" in out


# ------------------------------------------------------------------ effort per role


def test_effort_per_role_and_stage(tmp_path, config: AgentConfig) -> None:
    assert config.effort.roles == {
        StaffRole.PROCESS_ENGINEER: {"proposals": "high"},
        StaffRole.AUTOMATION_OT_ENGINEER: {"proposals": "high"},
    }
    llm = MockLLM()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="effort")
    used = {(r.agent_id, r.stage): r.effort for r in llm.requests if r.attempt == 1}
    assert used[("S-PE", "proposals")] == "high"
    assert used[("S-OT", "proposals")] == "high"
    assert used[("S-PM", "proposals")] == config.effort.proposals == "medium"
    assert used[("S-CTRL", "proposals")] == "medium"
    assert used[("S-PM", "decision")] == config.effort.decision
    assert used[("summarizer", "log")] == config.effort.summarizer

    data = config.model_dump()
    data["effort"]["roles"] = {"process_engineer": {"proposal": "high"}}
    with pytest.raises(ValidationError, match="unknown stage"):
        AgentConfig.model_validate(data)
