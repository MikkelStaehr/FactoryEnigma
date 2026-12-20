"""Retries that keep the first answer, cut-off answers, and the price catalog."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ubs_agents import price_catalog as pc
from ubs_agents.budget import BudgetGuard
from ubs_agents.calls import AgentCaller
from ubs_agents.cli import main
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MOCK_PAGE, MOCK_URL, MockLLM
from ubs_agents.llm.pricing import worst_case_usd
from ubs_agents.llm.types import LLMError, LLMRequest, LLMResult
from ubs_agents.orchestrator import Orchestrator
from ubs_agents.research_catalog import ResearchCatalog, extract
from ubs_agents.sources import SourceRegistry
from ubs_agents.store.jsonstore import JsonStore
from ubs_agents.ubs_questions import Question, QuestionsFile

from .conftest import SCENARIO

THINKING = {"type": "thinking", "thinking": "Mock reasoning", "signature": "sig"}


class ThinkingLLM(MockLLM):
    """Its answers start with a thinking block, as the real model's do."""

    def complete(self, request: LLMRequest) -> LLMResult:
        result = super().complete(request)
        *rest, last = result.conversation
        result.conversation = [*rest, {**last, "content": [THINKING, *last["content"]]}]
        return result


class FailingRetry(MockLLM):
    def complete(self, request: LLMRequest) -> LLMResult:
        if request.attempt == 2:
            raise LLMError("bad request: 400 Invalid `signature` in `thinking` block")
        return super().complete(request)


class CutOff(MockLLM):
    """Every answer stops at the output limit (the submission may be incomplete)."""

    def complete(self, request: LLMRequest) -> LLMResult:
        result = super().complete(request)
        result.stop_reason = "max_tokens"
        return result


def _caller(config: AgentConfig, llm: MockLLM, usd: float = 50.0) -> AgentCaller:
    return AgentCaller(
        run_id="t",
        round_=1,
        config=config,
        llm=llm,
        budget=BudgetGuard(usd, usd),
        registry=SourceRegistry(),
        spec_text="",
        briefing="",
    )


def _first_rejected() -> Any:
    seen: list[int] = []

    def validate(sub: Any) -> list[str]:
        seen.append(1)
        return ["first answer rejected"] if len(seen) == 1 else []

    return validate


def _price_call(caller: AgentCaller, validate: Any) -> tuple[Any, list[str]]:
    category = pc.CATEGORIES[0]
    return caller.call(
        agent=None,
        stage=pc.STAGE,
        task=pc.task_text(category, caller.config),
        submission=pc.PriceCategorySubmission,
        tool_name=pc.TOOL_NAME,
        tool_description="Submit.",
        effort="medium",
        web=True,
        system=(pc.SYSTEM,),
        include_briefing=False,
        model="claude-sonnet-5-5",
        validate=validate,
        meta={"category": category.id},
    )


def _thinking_blocks(request: LLMRequest) -> int:
    return sum(
        1
        for m in request.messages
        if m.get("role") == "assistant"
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "thinking"
    )


# ---------------------------------------------------------------------- A: the retry's tools


def test_retry_keeps_the_tools_and_the_thinking(config: AgentConfig) -> None:
    llm = ThinkingLLM()
    sub, errors = _price_call(_caller(config, llm), _first_rejected())
    first, retry = llm.requests
    assert (retry.web_searches, retry.web_fetches) == (first.web_searches, first.web_fetches)
    assert _thinking_blocks(retry) == 1  # replayed unchanged
    assert sub is not None and errors == []


def test_retry_with_fewer_web_tools_leaves_the_thinking_out(config: AgentConfig) -> None:
    llm = ThinkingLLM()
    probe = _caller(config, MockLLM())
    _price_call(probe, lambda s: [])
    first_worst = worst_case_usd(probe.llm.requests[0], config)  # type: ignore[attr-defined]
    # Room for the first attempt, not for a retry with the same tools.
    caller = _caller(config, llm, usd=first_worst + 0.001)
    sub, _ = _price_call(caller, _first_rejected())
    first, retry = llm.requests
    assert retry.web_searches + retry.web_fetches < first.web_searches + first.web_fetches
    assert _thinking_blocks(retry) == 0
    assert any("thinking was left out" in n for n in caller.notes)
    assert sub is not None


# ---------------------------------------------------------------------- B: a failed retry


def test_a_failed_retry_keeps_the_first_answer(config: AgentConfig) -> None:
    caller = _caller(config, FailingRetry())
    sub, errors = _price_call(caller, _first_rejected())
    assert sub is not None and sub.items  # the first attempt's answer
    assert errors == ["first answer rejected"]
    assert any("call failed" in n for n in caller.notes)
    assert any("the first attempt's answer is used" in n for n in caller.notes)


# ---------------------------------------------------------------------- C: cut-off answers


def test_a_cut_off_submission_is_sent_back(config: AgentConfig) -> None:
    llm = CutOff()
    _sub, errors = _price_call(_caller(config, llm), None)
    assert len(llm.requests) == 2  # one retry
    assert "cut off at the output limit" in llm.requests[1].messages[-1]["content"][0]["content"]
    assert any("cut off" in e for e in errors)


def test_a_cut_off_extract_is_not_saved(config: AgentConfig) -> None:
    llm = CutOff()
    entry, problem = extract(_caller(config, llm), MOCK_PAGE, "S-OT", date(2026, 12, 20))
    assert entry is None and problem is not None and "cut off" in problem
    request = llm.requests[0]
    assert request.max_tokens == config.limits.catalog_max_tokens
    assert f"At most {config.limits.catalog_max_products} products" in str(request.messages)


def test_a_complete_extract_is_saved(config: AgentConfig) -> None:
    entry, problem = extract(_caller(config, MockLLM()), MOCK_PAGE, "S-OT", date(2026, 12, 20))
    assert problem is None and entry is not None and entry.figure_count == 3


# ---------------------------------------------------------------------- E: the price catalog


def _category(cid: str = "pelleting", value: float = 3_000_000) -> pc.PriceCategory:
    return pc.PriceCategory(
        id=cid,
        name="Pelleting incl. drying",
        researched=date(2026, 12, 20),
        model="claude-sonnet-5-5",
        items=[
            pc.PriceItem(
                item="pelleting line with dryer, 1.2 t/h",
                unit="EUR per line",
                value=value,
                interval=[2_000_000, 5_000_000],
                confidence="low",
                basis="One contract award for a vegetable seed line, scaled by capacity.",
                sources=[pc.PriceSource(url="https://ted.europa.eu/x", gives="EUR 1.8M, 2022")],
            )
        ],
        searched="No used pelleting lines listed.",
    )


def test_price_catalog_round_trip_and_the_research_catalog_skips_it(tmp_path: Path) -> None:
    catalog = pc.PriceCatalog(pc.catalog_file(tmp_path), {"pelleting": _category()})
    catalog.save()
    loaded = pc.PriceCatalog.load(pc.catalog_file(tmp_path))
    assert loaded.categories["pelleting"].items[0].value == 3_000_000
    assert (tmp_path / "prices.yaml").read_text().startswith("# Price catalog")
    assert ResearchCatalog.load(tmp_path).entries == {}  # prices.yaml is not a page entry


def test_a_price_interval_must_contain_the_value() -> None:
    with pytest.raises(ValidationError, match="must be above 0 and contain"):
        _category(value=6_000_000)


def test_briefing_shows_ubs_prices_first_then_the_catalog(tmp_path: Path) -> None:
    questions = QuestionsFile(
        tmp_path / "q.md",
        open=[
            Question(
                id="Q-014",
                text="Har UBS referencepriser på halbyggeri (EUR/m2)?",
                answer="900 EUR/m2",
            ),
            Question(id="Q-005", text="Hvor mange operatører pr. skift?", answer="3"),
        ],
    )
    catalog = pc.PriceCatalog(tmp_path / "prices.yaml", {"pelleting": _category()})
    text = pc.briefing_text(catalog, questions)
    assert text.index("Prices from UBS") < text.index("### Pelleting incl. drying")
    assert "Q-014" in text and "900 EUR/m2" in text
    assert "Q-005" not in text  # not about prices
    assert "3,000,000 EUR per line [2,000,000-5,000,000], low confidence" in text
    assert "Do not research prices" in text
    empty = pc.briefing_text(pc.PriceCatalog(tmp_path / "none.yaml"))
    assert "no price catalog built yet" in empty


def test_unknown_price_sources_are_removed_after_the_retry(config: AgentConfig) -> None:
    caller = _caller(config, MockLLM())
    sub = pc.PriceCategorySubmission(
        items=[
            pc.PriceItem(
                item="hall",
                unit="EUR per m2",
                value=800,
                interval=[600, 1_100],
                confidence="medium",
                basis="x",
                sources=[pc.PriceSource(url="https://made-up.example/hall", gives="EUR 800/m2")],
            )
        ]
    )
    assert any("were not retrieved" in p for p in pc._check(sub, caller, 5))
    notes = pc._clean(sub, caller, 5)
    assert sub.items[0].sources == [] and sub.items[0].confidence == "low"
    assert len(notes) == 2


def test_build_price_catalog_with_the_mock(tmp_path: Path, capsys) -> None:
    out = tmp_path / "prices.yaml"
    args = ["build-price-catalog", "--mock", "--out", str(out), "--runs-dir", str(tmp_path)]
    assert main([*args, "--only", "pelleting,building", "--dry-run"]) == 0
    assert "Værst tænkelige i alt" in capsys.readouterr().out
    assert not out.exists()  # a dry run calls nothing

    assert main([*args, "--only", "pelleting,building"]) == 0
    catalog = pc.PriceCatalog.load(out)
    assert list(catalog.categories) == ["pelleting", "building"]
    assert catalog.categories["building"].items[0].sources[0].url == MOCK_URL
    assert list((tmp_path / "_price_catalog").glob("*.jsonl"))  # the raw calls

    assert main([*args, "--only", "pelleting"]) == 0  # already there: nothing to do
    assert "Intet at researche" in capsys.readouterr().out


def test_the_team_gets_the_price_catalog_in_its_briefing(tmp_path: Path, config) -> None:
    catalog_dir = tmp_path / "catalog"
    pc.PriceCatalog(pc.catalog_file(catalog_dir), {"pelleting": _category()}).save()
    llm = MockLLM()
    orchestrator = Orchestrator(
        config=config,
        llm=llm,
        store=JsonStore(tmp_path / "runs"),
        runs_dir=tmp_path / "runs",
        catalog_dir=catalog_dir,
    )
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="prices")
    proposals = next(r for r in llm.requests if r.stage == "proposals")
    briefing = proposals.messages[0]["content"][0]["text"]
    assert "## Price catalog" in briefing and "pelleting line with dryer" in briefing


def _benchmark() -> pc.WholePlantBenchmark:
    return pc.WholePlantBenchmark(
        id="kws_einbeck",
        name="KWS sugar beet seed production, Einbeck (DE)",
        value=51_000_000,
        unit="EUR in total",
        period="2019-2022",
        covers="storage centre, treatment and packing, an additional pelleting plant.",
        note="An expansion, not a greenfield plant.",
        sources=[pc.PriceSource(url="https://www.kws.com/x", gives="EUR 51 million")],
    )


def test_whole_plant_benchmarks_survive_a_build_and_reach_the_briefing(
    tmp_path: Path, capsys
) -> None:
    out = tmp_path / "prices.yaml"
    pc.PriceCatalog(out, {"pelleting": _category()}, [_benchmark()]).save()
    args = ["build-price-catalog", "--mock", "--out", str(out), "--runs-dir", str(tmp_path)]
    assert main([*args, "--only", "pelleting", "--redo"]) == 0
    capsys.readouterr()
    catalog = pc.PriceCatalog.load(out)
    assert [b.id for b in catalog.benchmarks] == ["kws_einbeck"]
    assert catalog.categories["pelleting"].items[0].item == "Mock pelleting, one line"
    text = pc.briefing_text(catalog)
    assert "Whole-plant benchmarks" in text
    assert "51,000,000 EUR in total (2019-2022)" in text and "https://www.kws.com/x" in text


def test_the_task_states_when_a_category_is_done(config: AgentConfig) -> None:
    lab = next(c for c in pc.CATEGORIES if c.id == "lab")
    task = pc.task_text(lab, config)
    assert "done only when you have searched EU tenders (TED) and fetched and read" in task
    assert "documented that nothing relevant exists" in task
    assert "X-ray or CT" in task and "multispectral" in task


def test_the_briefing_cuts_a_long_basis_but_the_file_keeps_it(tmp_path: Path) -> None:
    category = _category()
    category.items[0].basis = "word " * 200  # 1,000 characters
    catalog = pc.PriceCatalog(tmp_path / "prices.yaml", {"pelleting": category})
    catalog.save()
    line = next(x for x in pc.briefing_text(catalog).splitlines() if x.startswith("- pelleting"))
    basis = line.split("Basis: ", 1)[1].split(" Sources:", 1)[0]
    assert basis.endswith("…") and len(basis) <= pc.BRIEFING_BASIS_CHARS + 2
    assert pc.PriceCatalog.load(tmp_path / "prices.yaml").categories["pelleting"].items[0].basis
    assert (
        len(pc.PriceCatalog.load(tmp_path / "prices.yaml").categories["pelleting"].items[0].basis)
        > 900
    )
