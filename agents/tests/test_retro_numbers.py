"""The campaign retro quotes the simulator's campaign overview; a number more than 10 %
off is marked "afviger fra simulatoren" in the logs and the notebook."""

from __future__ import annotations

from pathlib import Path

import pytest

from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MockLLM
from ubs_agents.retro import check_numbers, flagged_count, text_numbers
from ubs_agents.schemas import Notebook, RetroSubmission

from .conftest import SCENARIO, make_orchestrator

OVERVIEW = {
    "campaign": 2,
    "totals": {
        "pelleted_raw_t": 5691.0,
        "raw_arrived_t": 6600.0,
        "raw_lost_t_by_kind": {"sorted_out": 466.0, "below_germination": 46.0},
        "raw_not_pelleted_t": 800.0,
        "capex_budget_left_eur": 16735978.0,
        "cost_per_unit_eur": 18.15,
        "yield_to_pelleting_pct": [25.0],
        "blocked_h_by_step": {"coating": 2415.0},
    },
    "rounds": [{"round": 22, "pelleted_raw_t": 0.0, "blocked_h": 4185.0}],
    "earlier_campaigns": {"campaign 1": {"pelleted_raw_t": 3202.0}},
}


def _check(*learned: str) -> list[list[str]]:
    return check_numbers(RetroSubmission(learned=list(learned)), OVERVIEW)["learned"]


def test_numbers_quoted_from_the_overview_pass() -> None:
    assert _check(
        "C2 pelleted 5,691 t of the 6,600 t that arrived; 800 t were not pelleted in time.",
        "Coating blocked for 2,415 h; in R22 the plant was blocked 4,185 h.",
        "Budget left EUR 16.7M; cost per unit 18.15 EUR; yield 25 %.",
        "C1 pelleted 3,202 t on the legacy lines.",
    ) == [[], [], [], []]


def test_a_figure_nested_under_a_unit_key_counts_with_that_unit() -> None:
    """`raw_lost_t_by_kind` holds tons: 466 t sorted out is quoted, not deviating (run 3's
    first retro was marked wrongly before)."""
    assert _check("466 t of raw seed was sorted out as process loss.") == [[]]
    assert _check("Coating was blocked 2,415 h in all.") == [[]]


def test_a_number_off_by_more_than_10_percent_is_flagged() -> None:
    [bad] = _check("The backlog of about 3,450 t was written off in August.")
    assert bad == ["3,450 t (overview: 800 t)"]  # compared with the figures for losses
    [bad] = _check("R20-R22 pelleted only 1,606 t.")  # a sum the overview does not hold
    assert bad == ["1,606 t (overview: 3,202 t)"]
    [bad] = _check("Cost per unit was 21 EUR.")
    assert bad == ["21 EUR (overview: 18.15 eur)"]


def test_what_the_check_leaves_out() -> None:
    """Round and campaign references, ids, rates, units the overview lacks and small
    counts are not figures to check."""
    text = "In R20-R22 and C2, M-PEL-1 and L-CLN-2 ran at 1.0 t/h, 2 lines, 14 days, 3 lots."
    assert text_numbers(text) == []
    [(value, unit, written, _)] = text_numbers("about EUR 16.5M left")
    assert (value, unit, written) == (16_500_000, "eur", "16.5M")
    [(value, unit, _, _)] = text_numbers("seed mass of 0.25 t per harvested t, and 45 %")[0:1] or [
        (None, None, None, None)
    ]
    assert value == 45 and unit == "pct"  # 0.25 t per t is a rate


@pytest.fixture(scope="module")
def flagged_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, object]:
    """A mock run to round 19 whose retro states a loss the simulator never had."""
    tmp = tmp_path_factory.mktemp("retro-numbers")
    retro = {
        "went_well": ["Campaign 1 ran on the legacy lines."],
        "do_differently": ["Order the pelleting line earlier."],
        "learned": ["About 3,450 t of raw seed was written off while waiting."],
    }
    llm = MockLLM(overrides={(19, None, "retro"): retro})
    orchestrator, store, _ = make_orchestrator(tmp, AgentConfig.load(), llm)
    run = orchestrator.start(SCENARIO, rounds=19, seed=1, max_usd=50, run_id="nums")
    assert run.status == "completed"
    return tmp / "runs", store, llm


def test_the_retro_quotes_the_overview_and_may_not_estimate(flagged_run) -> None:
    _, _, llm = flagged_run
    [request] = [r for r in llm.requests if r.stage == "retro"]
    task = request.messages[0]["content"][-1]["text"]
    assert '"overview": {"campaign": 1, "totals": {' in task
    assert "Do not estimate, round, add up, subtract or work out any other number" in " ".join(
        task.split()
    )
    assert '"raw_not_pelleted_t"' in task and '"pelleted_raw_t": 3202.0' in task


def test_a_deviating_number_is_marked_in_the_logs_and_the_notebook(flagged_run) -> None:
    runs, store, _ = flagged_run
    retro_md = (runs / "nums" / "log" / "retro_campaign_1.md").read_text()
    assert "**(afviger fra simulatoren: 3,450 t (overblikket:" in retro_md
    month = (runs / "nums" / "log" / "round_19.md").read_text()
    assert "campaign 1 retro: 1 number(s) deviate from the simulator's campaign overview" in month
    [row] = store.list_decision_logs("nums", 19)
    flags = row.data["retro"]["flags"]
    assert flags["learned"][0][0].startswith("3,450 t (overview:")
    assert flagged_count(flags) == 1
    lessons = Notebook.model_validate(store.get_round("nums", 19).notebook).lessons
    assert lessons[0].startswith("C1 learned: About 3,450 t of raw seed was written off")
    assert "[number check: 3,450 t (overview:" in lessons[0]
    assert lessons[1] == "C1 do differently: Order the pelleting line earlier."
