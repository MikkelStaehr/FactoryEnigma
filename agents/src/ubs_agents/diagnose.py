"""``ubs-agents diagnose-web``: the same web request on each web tool version.

Search: one query, run with each web_search version. Fetch: one URL, fetched with each
web_fetch version. The request is otherwise the same (model, effort, max uses, no other
web tool). The raw server-tool blocks are kept, so a failure shows its error code; the
outcomes are printed side by side and saved as JSON.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from ubs_agents.budget import BudgetGuard
from ubs_agents.config import AgentConfig
from ubs_agents.llm.anthropic_client import AnthropicLLM, web_errors
from ubs_agents.llm.pricing import cost_usd, worst_case_usd
from ubs_agents.llm.types import AccountBlocked, LLMError, LLMRequest, ToolSpec, Usage
from ubs_agents.schemas import tool_schema

Kind = Literal["search", "fetch"]

DEFAULT_QUERY = "Petkus gravity separator datasheet capacity kW"
DEFAULT_URL = "https://www.petkus.com/product-details/gravity-separator-g"
TOOLS: dict[Kind, tuple[str, str]] = {
    "search": ("web_search_20260209", "web_search_20250305"),
    "fetch": ("web_fetch_20260209", "web_fetch_20250910"),
}

SYSTEM = "You test a web tool for a seed-processing project. Follow the task exactly."

SEARCH_TASK = """Run web_search with exactly this query first: {target}
If it gives nothing useful, you may run up to {more} more searches of your own."""

FETCH_TASK = """Fetch exactly this URL with web_fetch first: {target}
If the page links to a datasheet or brochure (PDF) for the product, you may fetch up to
{more} of those links."""

REPORT = """Then call submit_diagnosis with:
- results: the results or documents you got (url, title), at most 10, and for each
  whether it gives a capacity (t/h) and an electrical power (kW)
- errors: every error the tool returned, verbatim (error code or message); empty if none
- summary: one or two sentences: did the tool work, and did it find a datasheet?"""


class DiagnosisResult(BaseModel):
    url: str
    title: str = ""
    gives_capacity: bool = False
    gives_kw: bool = False


class DiagnosisSubmission(BaseModel):
    results: list[DiagnosisResult] = []
    errors: list[str] = []
    summary: str


@dataclass
class Outcome:
    tool: str
    seconds: float = 0.0
    stop_reason: str = ""
    api_calls: int = 0
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    queries: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # from the raw server-tool blocks
    urls: list[str] = field(default_factory=list)  # every URL a search returned or fetched
    code_cells: int = 0  # code the model ran to filter results (dynamic filtering)
    submission: dict[str, Any] | None = None
    failure: str | None = None  # the request itself failed
    web_log: list[dict[str, Any]] = field(default_factory=list)

    @property
    def tokens_in(self) -> int:  # all input, cached or not
        u = self.usage
        return (
            u.input_tokens + u.cache_read_tokens + u.cache_write_5m_tokens + u.cache_write_1h_tokens
        )

    @property
    def datasheets(self) -> int:
        results = (self.submission or {}).get("results", [])
        return sum(1 for r in results if r.get("gives_capacity") and r.get("gives_kw"))


def kind_of(tool: str) -> Kind:
    return "search" if tool.startswith("web_search") else "fetch"


def _urls(log: list[dict[str, Any]]) -> list[str]:
    urls = []
    for block in log:
        content = block.get("content")
        if block.get("type") == "web_search_tool_result" and isinstance(content, list):
            urls += [r["url"] for r in content if isinstance(r, dict) and r.get("url")]
        is_fetch = block.get("type") == "web_fetch_tool_result" and isinstance(content, dict)
        if is_fetch and content.get("url"):
            urls.append(content["url"])
    return list(dict.fromkeys(urls))


def tool_config(config: AgentConfig, tool: str) -> AgentConfig:
    """The config with ``tool`` as the web_search or web_fetch version."""
    web_tools = config.web_tools.model_copy(update={kind_of(tool): tool})
    return config.model_copy(update={"web_tools": web_tools})


def build_request(tool: str, target: str, uses: int, model: str, effort: str) -> LLMRequest:
    kind = kind_of(tool)
    task = SEARCH_TASK if kind == "search" else FETCH_TASK
    return LLMRequest(
        round=0,
        agent_id="diagnose",
        role="diagnose",
        stage="diagnose",
        model=model,
        max_tokens=4000,
        system=(SYSTEM,),
        messages=(
            {
                "role": "user",
                "content": task.format(target=target, more=max(uses - 1, 0)) + "\n" + REPORT,
            },
        ),
        submit_tool=ToolSpec(
            "submit_diagnosis", "Submit what the tool returned.", tool_schema(DiagnosisSubmission)
        ),
        effort=effort,
        web_searches=uses if kind == "search" else 0,
        web_fetches=uses if kind == "fetch" else 0,
    )


def run_one(
    config: AgentConfig,
    tool: str,
    target: str,
    uses: int,
    model: str,
    budget: BudgetGuard,
    llm: Any | None = None,
) -> Outcome:
    config = tool_config(config, tool)
    request = build_request(tool, target, uses, model, config.effort.proposals)
    budget.check(worst_case_usd(request, config))
    outcome = Outcome(tool=tool)
    client = llm or AnthropicLLM(config)
    start = time.monotonic()
    try:
        result = client.complete(request)
    except AccountBlocked:  # the next tool version would be refused too
        raise
    except LLMError as exc:
        outcome.failure = str(exc)
        outcome.seconds = time.monotonic() - start
        return outcome
    outcome.seconds = time.monotonic() - start
    outcome.cost_usd = cost_usd(result.usage, model, config)
    budget.charge(outcome.cost_usd)
    outcome.stop_reason = result.stop_reason
    outcome.api_calls = result.api_calls
    outcome.usage = result.usage
    outcome.queries = result.queries
    outcome.web_log = result.web_log
    outcome.errors = web_errors(result.web_log)
    outcome.urls = _urls(result.web_log)
    outcome.code_cells = sum(
        1
        for b in result.web_log
        if b.get("type") == "server_tool_use" and "code_execution" in str(b.get("name"))
    )
    call = result.submission("submit_diagnosis")
    if call is not None:
        try:
            outcome.submission = DiagnosisSubmission.model_validate(call.input).model_dump()
        except ValidationError:
            outcome.submission = {"raw": call.input}
    elif result.text:
        outcome.submission = {"summary": result.text[:1500]}
    return outcome


def _cell(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def comparison(outcomes: list[Outcome], target: str, model: str, uses: int) -> str:
    kind = kind_of(outcomes[0].tool)
    width = 26
    used = [
        o.usage.web_search_requests if kind == "search" else o.usage.web_fetch_requests
        for o in outcomes
    ]
    rows: list[tuple[str, list[str]]] = [
        ("Søgninger kørt" if kind == "search" else "Hentninger", [str(n) for n in used]),
        ("Fejl fra værktøjet", [str(len(o.errors)) for o in outcomes]),
        ("Kodeceller (filtrering)", [str(o.code_cells) for o in outcomes]),
        ("URL'er" if kind == "search" else "Hentede URL'er", [str(len(o.urls)) for o in outcomes]),
        ("Datablade med t/h og kW", [str(o.datasheets) for o in outcomes]),
        ("API-kald (pause_turn)", [str(o.api_calls) for o in outcomes]),
        (
            "Tokens ind (alle) / ud",
            [f"{o.tokens_in:,} / {o.usage.output_tokens:,}" for o in outcomes],
        ),
        ("Pris", [f"${o.cost_usd:.4f}" for o in outcomes]),
        ("Tid", [f"{o.seconds:.0f} s" for o in outcomes]),
        ("Stop", [(o.failure and "kald fejlede") or o.stop_reason for o in outcomes]),
    ]
    tool_name = "web_search" if kind == "search" else "web_fetch"
    lines = [
        f"Diagnose af {tool_name}: «{target}»",
        f"Model {model}, højst {uses} brug, intet andet web-værktøj.",
        "",
        " " * width + "".join(f"{_cell(o.tool, width):<{width}}" for o in outcomes),
    ]
    lines += [f"{label:<{width}}" + "".join(f"{v:<{width}}" for v in vals) for label, vals in rows]
    for o in outcomes:
        lines += ["", f"## {o.tool}"]
        if o.failure:
            lines.append(f"Kaldet fejlede: {o.failure}")
            continue
        if kind == "search":
            lines.append("Søgte efter: " + ("; ".join(f"«{q}»" for q in o.queries) or "-"))
        lines.append("Fejl: " + ("; ".join(o.errors) or "ingen"))
        for url in o.urls[:8]:
            lines.append(f"  - {url}")
        if len(o.urls) > 8:
            lines.append(f"  - ... {len(o.urls) - 8} til")
        summary = (o.submission or {}).get("summary")
        if summary:
            lines.append(f"Modellens vurdering: {' '.join(str(summary).split())}")
        reported = (o.submission or {}).get("errors") or []
        if reported:
            lines.append("Fejl modellen så: " + "; ".join(map(str, reported)))
    return "\n".join(lines)


def save(outcomes: list[Outcome], target: str, model: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "target": target,
        "model": model,
        "at": datetime.now(UTC).isoformat(),
        "outcomes": [asdict(o) for o in outcomes],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
