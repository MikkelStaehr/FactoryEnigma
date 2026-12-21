"""Units: Anthropic request/response handling, pricing, notebook, roles and store."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from ubs_agents.config import AgentConfig
from ubs_agents.llm.anthropic_client import (
    FALLBACK_BETA,
    AnthropicLLM,
    build_kwargs,
    parse_content,
    usage_from,
)
from ubs_agents.llm.pricing import cost_usd, worst_case_usd
from ubs_agents.llm.types import LLMRequest, ToolSpec, Usage
from ubs_agents.notebook import tokens, trim
from ubs_agents.roles import active_agents
from ubs_agents.schemas import Notebook
from ubs_agents.store.jsonstore import JsonStore
from ubs_agents.store.records import RunRecord
from ubs_sim import FactoryState

from .conftest import SCENARIO


def request(model: str = "claude-sonnet-5-5", web: int = 4) -> LLMRequest:
    return LLMRequest(
        round=1,
        agent_id="S-PE",
        role="process_engineer",
        stage="proposals",
        model=model,
        max_tokens=16000,
        system=("team rules and SPEC", "role prompt"),
        messages=({"role": "user", "content": "briefing"},),
        submit_tool=ToolSpec("submit_proposals", "Submit.", {"type": "object"}),
        effort="medium",
        web_searches=web,
        web_fetches=web,
    )


def test_request_kwargs(config: AgentConfig) -> None:
    kwargs = build_kwargs(request(), [{"role": "user", "content": "x"}], config)
    assert kwargs["model"] == "claude-sonnet-5-5"
    assert all(b["cache_control"] == {"type": "ephemeral", "ttl": "1h"} for b in kwargs["system"])
    assert kwargs["cache_control"] == {"type": "ephemeral"}  # web tools: many steps
    assert "cache_control" not in build_kwargs(request(web=0), [], config)  # one step
    tools = {t["name"]: t for t in kwargs["tools"]}
    assert tools["web_search"] == {
        "type": "web_search_20250305",  # basic: dynamic filtering failed in the diagnostic
        "name": "web_search",
        "max_uses": 4,
    }
    assert tools["web_fetch"] == {
        "type": "web_fetch_20250910",
        "name": "web_fetch",
        "max_uses": 4,
        "max_content_tokens": config.web_tools.fetch_max_content_tokens,
    }
    assert tools["submit_proposals"]["input_schema"] == {"type": "object"}
    assert kwargs["tool_choice"] == {"type": "auto"}  # forced tool use is not allowed
    assert kwargs["output_config"] == {"effort": "medium"}
    assert kwargs["betas"] == [FALLBACK_BETA] and kwargs["fallbacks"] == "default"

    haiku = build_kwargs(request("claude-haiku-5-5"), [], config)
    assert [t["name"] for t in haiku["tools"]] == ["web_search", "web_fetch", "submit_proposals"]
    assert "fallbacks" not in haiku  # Haiku has no server-side fallback
    other = build_kwargs(request("claude-other-model"), [], config)
    assert [t["name"] for t in other["tools"]] == ["submit_proposals"]  # no web tools


def test_parse_content_collects_calls_and_every_url() -> None:
    content = [
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {}},
        {
            "type": "web_search_tool_result",
            "content": [{"type": "web_search_result", "url": "https://a.example/1", "title": "A"}],
        },
        {
            "type": "web_search_tool_result",
            "content": {"type": "web_search_tool_result_error", "error_code": "max_uses_exceeded"},
        },
        {
            "type": "web_fetch_tool_result",
            "content": {
                "type": "web_fetch_result",
                "url": "https://b.example/2",
                "content": {"type": "document", "title": "B"},
            },
        },
        {
            "type": "text",
            "text": "Found it.",
            "citations": [
                {"type": "web_search_result_location", "url": "https://a.example/1", "title": "A"}
            ],
        },
        {"type": "tool_use", "id": "t1", "name": "submit_proposals", "input": {"proposals": []}},
    ]
    text, calls, web = parse_content(content)
    assert text == "Found it."
    assert [(c.name, c.input) for c in calls] == [("submit_proposals", {"proposals": []})]
    assert [(w.url, w.kind) for w in web] == [
        ("https://a.example/1", "search"),
        ("https://b.example/2", "fetch"),
        ("https://a.example/1", "citation"),
    ]


def test_usage_and_cost(config: AgentConfig) -> None:
    usage = usage_from(
        {
            "input_tokens": 1000,
            "output_tokens": 2000,
            "cache_read_input_tokens": 10_000,
            "cache_creation_input_tokens": 5000,
            "cache_creation": {
                "ephemeral_5m_input_tokens": 1000,
                "ephemeral_1h_input_tokens": 4000,
            },
            "server_tool_use": {"web_search_requests": 3, "web_fetch_requests": 1},
        }
    )
    assert usage == Usage(1000, 2000, 1000, 4000, 10_000, 3, 1)
    expected = (1000 * 2 + 2000 * 10 + 10_000 * 0.2 + 1000 * 2 * 1.25 + 4000 * 2 * 2) / 1e6
    expected += 3 * 10 / 1000
    assert cost_usd(usage, "claude-sonnet-5-5", config) == pytest.approx(expected)
    assert worst_case_usd(request(), config) > cost_usd(usage, "claude-sonnet-5-5", config)


def test_unknown_model_price_is_an_error(config: AgentConfig) -> None:
    with pytest.raises(ValueError, match="no price configured"):
        cost_usd(Usage(), "claude-unknown", config)


class FakeMessages:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = responses
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def _response(stop: str, content: list[dict], out: int) -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop,
        content=content,
        model="claude-sonnet-5-5",
        usage={"input_tokens": 100, "output_tokens": out},
    )


def test_pause_turn_is_resumed(config: AgentConfig) -> None:
    paused = _response(
        "pause_turn",
        [{"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {}}],
        10,
    )
    done = _response(
        "tool_use",
        [{"type": "tool_use", "id": "t1", "name": "submit_proposals", "input": {"proposals": []}}],
        20,
    )
    messages = FakeMessages([paused, done])
    client = SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))
    result = AnthropicLLM(config, client=client).complete(request())
    assert result.api_calls == 2
    assert result.usage.output_tokens == 30
    assert result.submission("submit_proposals") is not None
    # The paused turn is sent back as it is, with no new user message.
    assert messages.calls[1]["messages"][-1] == {"role": "assistant", "content": paused.content}


def test_notebook_is_trimmed_to_its_limit() -> None:
    notebook = Notebook(
        plan=["keep the plan"], decisions=[f"r{i}: decision {i}" * 5 for i in range(200)]
    )
    trimmed = trim(notebook, max_tokens=300, chars_per_token=3.0)
    assert tokens(trimmed, 3.0) <= 300
    assert trimmed.plan == ["keep the plan"]
    assert trimmed.decisions[-1] == notebook.decisions[-1]  # newest kept


def test_active_agents_exclude_operators_and_former_staff() -> None:
    state = FactoryState.load(SCENARIO)
    data = state.model_dump()
    data["current_round"] = 3
    data["staff"] += [
        {
            "id": "S-OP-1",
            "role": "operator",
            "wage_class": "blue_collar",
            "hourly_rate_dkk": 240,
            "hired_round": 1,
        },
        {
            "id": "S-RISK",
            "role": "risk_manager",
            "wage_class": "management",
            "hourly_rate_dkk": 500,
            "hired_round": 1,
            "left_round": 3,
        },
    ]
    agents = active_agents(FactoryState.model_validate(data))
    assert [a.staff_id for a in agents] == ["S-PM", "S-PE", "S-OT", "S-CTRL"]


def test_json_store_round_trip(tmp_path) -> None:
    store = JsonStore(tmp_path)
    run = RunRecord(
        id="r1",
        scenario="x",
        seed=1,
        max_usd=3,
        target_rounds=1,
        start_round=1,
        log_language="da",
        config={},
    )
    store.save_run(run)
    store.save_run(run.model_copy(update={"status": "completed"}))
    assert store.get_run("r1").status == "completed"
    state = FactoryState.load(SCENARIO)
    store.save_state("r1", 1, state)
    assert store.load_state("r1", 1) == state


@pytest.mark.skipif(not os.environ.get("SUPABASE_DB_URL"), reason="no database configured")
def test_postgres_store_round_trip() -> None:
    from ubs_agents.store.postgres import PostgresStore

    store = PostgresStore(os.environ["SUPABASE_DB_URL"])
    store.init_schema()
    run = RunRecord(
        id="pytest-run",
        scenario="x",
        seed=1,
        max_usd=3,
        target_rounds=1,
        start_round=1,
        log_language="da",
        config={},
    )
    store.save_run(run)
    assert store.get_run("pytest-run").id == "pytest-run"


def test_empty_system_blocks_are_not_sent(config: AgentConfig) -> None:
    req = LLMRequest(
        round=1,
        agent_id="summarizer",
        role="summarizer",
        stage="log",
        model="claude-haiku-5-5",
        max_tokens=1000,
        system=("Write the log.", ""),
        messages=({"role": "user", "content": "x"},),
        submit_tool=ToolSpec("submit_log", "Submit.", {"type": "object"}),
    )
    assert [b["text"] for b in build_kwargs(req, [], config)["system"]] == ["Write the log."]


def test_briefing_states_campaigns_cutoffs_and_raw_seed() -> None:
    from ubs_agents.briefing import state_summary

    text = state_summary(FactoryState.load(SCENARIO))
    assert "Campaign 1: rounds 8-14" in text
    assert "Campaign 2: rounds 20-26" in text and "Campaign 3: rounds 32-38" in text
    # 1 March minus 45 days; year 2 (2028) is a leap year, so 16 January.
    assert "from 16 January year 2 (round 13, intake cutoff 45 days)" in text
    assert "Raw seed is bought per harvested ton at its genetic line's price" in text
    # Yield and raw seed: the cap, today's and new lines' yields, prices per line.
    assert "The raw material allows at most 27.0%" in text
    assert "so 19.9% reaches pelleting (UBS: about 20 %)" in text
    assert "Units per harvested t: 149 / 186 / 202." in text
    assert "GL-06 4,470 (30.0 / 22.1)" in text
    # Industry 4.5 effects: the yield effect is flagged as the most uncertain and valuable.
    assert "### Industry 4.5 effects" in text
    assert "process loss -10% (interval [0.0, 0.2])" in text
    assert "THE MOST UNCERTAIN AND THE MOST VALUABLE EFFECT" in text
    assert "Monitored now: none." in text and "Now: no." in text
