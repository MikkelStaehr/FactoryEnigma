"""Web tools: raw tool blocks in the message records, error codes, tool versions,
the diagnostic command and the supplier websites in the briefing."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from ubs_agents.briefing import briefing
from ubs_agents.budget import BudgetExceeded, BudgetGuard
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.diagnose import build_request, comparison, run_one, tool_config
from ubs_agents.llm.anthropic_client import web_errors, web_tool_log
from ubs_agents.llm.pricing import cost_usd, worst_case_usd
from ubs_agents.llm.types import LLMRequest, LLMResult, ToolCall, Usage
from ubs_agents.schemas import Notebook
from ubs_agents.sources import SourceRegistry
from ubs_sim import FactoryState

from .conftest import SCENARIO

# What a call with dynamic filtering returned in the diagnostic of 19-12-2026 (trimmed):
# the search worked, the model's filtering code crashed on it.
FILTER_CRASH: list[dict[str, Any]] = [
    {
        "type": "server_tool_use",
        "id": "srv_code",
        "name": "code_execution",
        "input": {"code": "r = await web_search({'query': 'Petkus gravity separator'})"},
    },
    {
        "type": "server_tool_use",
        "id": "srv_search",
        "name": "web_search",
        "input": {"query": "Petkus gravity separator"},
    },
    {
        "type": "web_search_tool_result",
        "tool_use_id": "srv_search",
        "content": [
            {
                "type": "web_search_result",
                "url": "https://www.petkus.com/product-details/gravity-separator-g",
                "title": "Gravity Separators G Series",
                "encrypted_content": "x" * 5000,
            }
        ],
    },
    {
        "type": "code_execution_tool_result",
        "tool_use_id": "srv_code",
        "content": {
            "type": "code_execution_result",
            "return_code": 1,
            "stdout": "",
            "stderr": 'Traceback (most recent call last):\n  File "cell.py", line 10\n'
            "AttributeError: 'str' object has no attribute 'get'\n",
        },
    },
]

SEARCH_ERROR: list[dict[str, Any]] = [
    {"type": "server_tool_use", "id": "s2", "name": "web_search", "input": {"query": "Satec"}},
    {
        "type": "web_search_tool_result",
        "tool_use_id": "s2",
        "content": {"type": "web_search_tool_result_error", "error_code": "too_many_requests"},
    },
    {
        "type": "web_fetch_tool_result",
        "tool_use_id": "f1",
        "content": {"type": "web_fetch_tool_error", "error_code": "url_not_accessible"},
    },
]


def test_the_raw_tool_blocks_are_kept_trimmed() -> None:
    page = {
        "type": "web_fetch_tool_result",
        "tool_use_id": "f2",
        "content": {
            "type": "web_fetch_result",
            "url": "https://www.petkus.com/",
            "content": {"type": "document", "source": {"type": "text", "data": "y" * 20_000}},
        },
    }
    content = [
        {"type": "text", "text": "Searching."},
        *FILTER_CRASH,
        page,
        {"type": "tool_use", "id": "t1", "name": "submit_proposals", "input": {}},
    ]
    log = web_tool_log(content)
    assert [b["type"] for b in log] == [
        "server_tool_use",
        "server_tool_use",
        "web_search_tool_result",
        "code_execution_tool_result",
        "web_fetch_tool_result",
    ]  # no text, no client tool call
    assert "encrypted_content" not in log[2]["content"][0]  # opaque, dropped
    data = log[4]["content"]["content"]["source"]["data"]
    assert len(data) < 1000 and data.endswith("(20000 chars)")
    assert len(json.dumps(log)) < 5000


def test_errors_name_the_code_and_what_it_was_for() -> None:
    assert web_errors(web_tool_log(FILTER_CRASH)) == [
        "code_execution: exit 1: AttributeError: 'str' object has no attribute 'get'"
    ]  # the last line of the traceback
    assert web_errors(SEARCH_ERROR) == [
        "web_search: too_many_requests (Satec)",
        "web_fetch: url_not_accessible",
    ]
    assert web_errors(web_tool_log(FILTER_CRASH[:3])) == []  # the search itself worked


class ScriptedLLM:
    """Returns one prepared result, whatever the request."""

    cache_namespace = "test"

    def __init__(self, web_log: list[dict[str, Any]], submission: dict[str, Any]) -> None:
        self.web_log = web_log
        self.submission = submission
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        return LLMResult(
            text="",
            tool_calls=[ToolCall("t1", request.submit_tool.name, self.submission)],
            web_results=[],
            usage=Usage(input_tokens=1000, output_tokens=200, web_search_requests=1),
            stop_reason="tool_use",
            model=request.model,
            conversation=[],
            queries=["Satec"],
            web_log=self.web_log,
        )


def test_a_call_records_its_web_blocks_and_errors(config: AgentConfig) -> None:
    from pydantic import BaseModel

    class Answer(BaseModel):
        text: str

    caller = AgentCaller(
        run_id="r",
        round_=1,
        config=config,
        llm=ScriptedLLM(SEARCH_ERROR, {"text": "ok"}),
        budget=BudgetGuard(5, 5),
        registry=SourceRegistry(),
        spec_text="",
        briefing="",
    )
    sub, errors = caller.call(
        agent=None,
        stage="log",
        task="Write.",
        submission=Answer,
        tool_name="submit",
        tool_description="Submit.",
        effort=None,
    )
    assert sub is not None and not errors
    content = caller.records[0].content
    assert content["web"] == SEARCH_ERROR
    assert content["web_errors"] == [
        "web_search: too_many_requests (Satec)",
        "web_fetch: url_not_accessible",
    ]
    assert caller.notes == [
        "summarizer log: 2 web tool error(s): web_search: too_many_requests (Satec); "
        "web_fetch: url_not_accessible"
    ]


def test_tool_versions_are_checked_and_fetches_are_capped(config: AgentConfig) -> None:
    data = config.model_dump()
    data["web_tools"]["search"] = "web_search_2099"
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(data)
    data = config.model_dump()
    data["suppliers"] = [{"name": "X", "url": "http://x.example", "offers": "-"}]
    with pytest.raises(ValidationError, match="https"):
        AgentConfig.model_validate(data)


# Usage of the diagnostic calls of 19-12-2026: (tool, target, max uses, usage).
MEASURED = [
    (
        "web_search_20250305",
        "Petkus gravity separator datasheet capacity kW",
        3,
        Usage(6, 1095, 6839, 3107, 3350, 1, 0),
    ),
    (
        "web_search_20260209",
        "Petkus gravity separator datasheet capacity kW",
        3,
        Usage(12, 1603, 2969, 6255, 30183, 1, 0),
    ),
    (
        "web_fetch_20250910",
        "https://www.petkus.com/product-details/gravity-separator-g",
        3,
        Usage(6, 301, 4682, 1344, 1613, 0, 1),
    ),
    (
        "web_fetch_20260209",
        "https://www.petkus.com/product-details/gravity-separator-g",
        3,
        Usage(12, 773, 4434, 4841, 25012, 0, 1),
    ),
    (
        "web_fetch_20250910",  # a 7-page PDF: more than the content cap
        "https://howto.petkus-group.com/wp-content/uploads/2023/11/E_Portfolio_EN_2023-11.pdf",
        1,
        Usage(6, 345, 18421, 0, 2981, 0, 1),
    ),
    (
        "web_fetch_20250910",
        "https://www.ptchronos.com/solutions-for/seed-packaging-equipment",
        1,
        Usage(6, 325, 7679, 0, 2963, 0, 1),
    ),
]


@pytest.mark.parametrize(("tool", "target", "uses", "usage"), MEASURED)
def test_the_worst_case_covers_the_measured_calls(
    config: AgentConfig, tool: str, target: str, uses: int, usage: Usage
) -> None:
    model = "claude-sonnet-5-5"
    request = build_request(tool, target, uses, model, "medium")
    worst = worst_case_usd(request, tool_config(config, tool))
    assert worst >= cost_usd(usage, model, config)
    # ... also without the output, which is capped by max_tokens anyway
    no_output = Usage(**{**usage.__dict__, "output_tokens": 0})
    assert worst - request.max_tokens * 10 / 1e6 >= cost_usd(no_output, model, config)


def test_a_call_gets_fewer_web_uses_when_the_quota_does_not_fit(config: AgentConfig) -> None:
    from pydantic import BaseModel

    from ubs_agents.roles import active_agents

    class Answer(BaseModel):
        text: str

    agent = next(a for a in active_agents(FactoryState.load(SCENARIO)) if a.staff_id == "S-PE")
    llm = ScriptedLLM([], {"text": "ok"})

    def caller(budget: BudgetGuard) -> AgentCaller:
        return AgentCaller(
            run_id="r",
            round_=1,
            config=config,
            llm=llm,
            budget=budget,
            registry=SourceRegistry(),
            spec_text="",
            briefing="",
        )

    def call(c: AgentCaller) -> None:
        c.call(
            agent=agent,
            stage="proposals",
            task="Research.",
            submission=Answer,
            tool_name="submit",
            tool_description="Submit.",
            effort=None,
            web=True,
            reserve=0.6,
        )

    roomy = caller(BudgetGuard(10, 10))
    call(roomy)
    assert (llm.requests[-1].web_searches, llm.requests[-1].web_fetches) == (6, 6)
    assert roomy.notes == []

    tight = caller(BudgetGuard(10, 1.2))  # 0.6 left after the reserve
    call(tight)
    cut = llm.requests[-1]
    assert 1 <= cut.web_searches < 6 and cut.web_fetches < 6
    assert cut.web_searches >= cut.web_fetches
    assert worst_case_usd(cut, config) <= 0.6
    assert tight.notes == [
        f"S-PE proposals: web tools cut to {cut.web_searches} search(es) and "
        f"{cut.web_fetches} fetch(es) to fit the budget"
    ]

    with pytest.raises(BudgetExceeded):
        call(caller(BudgetGuard(10, 0.65)))  # not even one search fits


def test_the_briefing_lists_the_supplier_websites(config: AgentConfig) -> None:
    state = FactoryState.load(SCENARIO)
    text = briefing(state, None, Notebook(), suppliers=config.suppliers)
    section = text[text.index("## Supplier websites") :]
    assert "Fetch them directly with web_fetch" in section
    assert "- PETKUS Technologie (DE): https://www.petkus.com/ (" in section
    names = [s.name for s in config.suppliers]
    for expected in ("Cimbria", "Westrup", "Bühler", "SATEC", "Incotec"):
        assert any(expected in n for n in names), expected
    assert len({s.url for s in config.suppliers}) == len(config.suppliers)
    assert "## Supplier websites" not in briefing(state, None, Notebook())


def test_the_diagnostic_runs_each_version_and_compares(config: AgentConfig) -> None:
    budget = BudgetGuard(1, 1)
    submission = {
        "results": [{"url": "https://a", "gives_capacity": True, "gives_kw": True}],
        "errors": [],
        "summary": "Worked.",
    }
    crash = ScriptedLLM(FILTER_CRASH, submission)
    clean = ScriptedLLM(FILTER_CRASH[1:3], submission)
    outcomes = [
        run_one(config, "web_search_20260209", "Petkus", 3, "claude-sonnet-5-5", budget, crash),
        run_one(config, "web_search_20250305", "Petkus", 3, "claude-sonnet-5-5", budget, clean),
    ]
    request = crash.requests[0]
    assert request.web_searches == 3 and request.web_fetches == 0
    assert "exactly this query first: Petkus" in request.messages[0]["content"]
    assert [len(o.errors) for o in outcomes] == [1, 0]
    assert [o.code_cells for o in outcomes] == [1, 0]
    assert outcomes[0].urls == ["https://www.petkus.com/product-details/gravity-separator-g"]
    assert outcomes[0].datasheets == 1
    text = comparison(outcomes, "Petkus", "claude-sonnet-5-5", 3)
    assert "web_search_20260209" in text and "web_search_20250305" in text
    assert "AttributeError: 'str' object has no attribute 'get'" in text
    assert budget.spent_run > 0

    fetch = ScriptedLLM([], submission)
    run_one(
        config, "web_fetch_20250910", "https://x.example/", 2, "claude-sonnet-5-5", budget, fetch
    )
    assert fetch.requests[0].web_fetches == 2 and fetch.requests[0].web_searches == 0
