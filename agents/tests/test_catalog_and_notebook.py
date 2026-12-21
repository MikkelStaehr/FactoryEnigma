"""The research catalog, the notebook upkeep, models per role and stage, the worst case
of a conversation with a PDF, and the smaller fixes (resume label, research plan caps)."""

from __future__ import annotations

import base64
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ubs_agents.briefing import notebook_text
from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MOCK_URL, MockLLM
from ubs_agents.llm.pricing import content_tokens, cost_usd, pdf_pages, worst_case_usd
from ubs_agents.llm.types import FetchedDocument, LLMRequest, ToolSpec, Usage
from ubs_agents.notebook import apply_closures
from ubs_agents.research_catalog import (
    OTHER_AREAS,
    PROCESS_STEPS,
    CatalogEntry,
    CatalogFigure,
    CatalogProduct,
    CatalogStage,
    ResearchCatalog,
    entry_id,
)
from ubs_agents.schemas import DecisionSubmission, Notebook, NotebookClosure
from ubs_agents.stages import RoundWork

from .conftest import SCENARIO, make_orchestrator

SHEET = "https://supplier.example/gravity-table-datasheet.pdf"


def _entry(url: str, stage: str = "cleaning_calibration") -> CatalogEntry:
    return CatalogEntry(
        id=entry_id(url, "Supplier", "GT-5"),
        url=url,
        title="GT-5 datasheet",
        supplier="Supplier",
        products=[
            CatalogProduct(
                model="GT-5",
                kind="gravity separator",
                stages=[stage],
                figures=[
                    CatalogFigure(name="capacity", value=5, unit="t/h", note="clover"),
                    CatalogFigure(name="fan power", value=15, unit="kW"),
                    CatalogFigure(name="length", value=3.9, unit="m"),
                ],
            )
        ],
        notes="Industrial scale; no price.",
        fetched=date(2026, 12, 19),
        run_id="earlier-run",
        round=2,
        agent_id="S-PE",
    )


def _briefing_of(llm: MockLLM, round_: int, agent: str, stage: str) -> str:
    request = next(
        r for r in llm.requests if r.round == round_ and r.agent_id == agent and r.stage == stage
    )
    return request.messages[0]["content"][0]["text"]


# ------------------------------------------------------------------ research catalog


def test_the_catalog_stages_match_the_process_steps() -> None:
    assert set(CatalogStage.__args__) == set(PROCESS_STEPS) | set(OTHER_AREAS)  # type: ignore[attr-defined]


def test_every_fetched_page_goes_to_the_catalog_and_into_the_briefing(tmp_path, config):
    llm = MockLLM()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=3, seed=1, max_usd=20, run_id="cat")
    catalog = ResearchCatalog.load(tmp_path / "runs" / "cat" / "research_catalog")
    entry = catalog.get(MOCK_URL)
    assert entry is not None and entry.supplier == "Mock Machines"
    assert entry.products[0].figures[0].unit == "t/h"
    assert (entry.run_id, entry.round, entry.fetched) == ("cat", 1, date.today())
    # One extraction per page, by the summarizer model, with the page attached.
    extractions = [r for r in llm.requests if r.stage == "catalog"]
    assert len(extractions) == 1 and extractions[0].model == config.models.summarizer
    page = extractions[0].messages[0]["content"][0]["text"]
    assert "Mock cleaner MC-4" in page
    # Round 2's research briefing shows it; the decision calls never get the catalog.
    assert "MC-4 (fine cleaner; cleaning_calibration): capacity 4 t/h (wheat)" in _briefing_of(
        llm, 2, "S-PE", "proposals"
    )
    assert "MC-4" not in _briefing_of(llm, 3, "S-PM", "decision")


def test_catalog_pages_are_valid_sources_across_runs(tmp_path, config):
    shared = tmp_path / "research_catalog"
    ResearchCatalog(shared).save(_entry(SHEET))

    def found(request: LLMRequest) -> dict[str, Any]:
        return {
            "research": [
                {
                    "task_id": t["id"],
                    "status": "found",
                    "findings": "GT-5: 5 t/h, 15 kW, 3.9 m (catalog).",
                    "queries": [f"mock search {t['id']}"],
                    "sources": [SHEET],
                    "datasheets": [SHEET],  # never fetched in this run
                }
                for t in request.meta["tasks"]
            ]
        }

    llm = MockLLM(overrides={(1, "S-PE", "proposals"): found})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.catalog_dir = shared
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="reuse")
    assert not any(r.agent_id == "S-PE" and r.attempt == 2 for r in llm.requests)
    assert "GT-5 (gravity separator; cleaning_calibration)" in _briefing_of(
        llm, 1, "S-PE", "proposals"
    )
    log = (tmp_path / "runs" / "reuse" / "log" / "round_01.md").read_text(encoding="utf-8")
    research = log.split("## Research")[1].split("\n## ")[0]
    assert "| R1 | S-PE |" in research and "| fundet |" in research
    assert ResearchCatalog.load(shared).get(SHEET) is not None  # the shared file stays


def test_a_page_fetched_again_is_extracted_again_only_with_a_reason(tmp_path, config):
    shared = tmp_path / "research_catalog"
    ResearchCatalog(shared).save(_entry(MOCK_URL))

    def refetched(request: LLMRequest) -> dict[str, Any]:
        answer = MockLLM()._default_proposals(request)
        answer["refetched"] = [{"url": MOCK_URL, "missing": "the motor power in kW"}]
        return answer

    llm = MockLLM(overrides={(1, "S-PE", "proposals"): refetched})
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.catalog_dir = shared
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="again")
    extractions = [r for r in llm.requests if r.stage == "catalog"]
    assert len(extractions) == 1  # only S-PE said what was missing
    assert (
        "because this was missing: the motor power in kW"
        in (extractions[0].messages[0]["content"][-1]["text"])
    )
    entry = ResearchCatalog.load(shared).get(MOCK_URL)
    assert entry is not None and (entry.agent_id, entry.run_id) == ("S-PE", "again")
    log = (tmp_path / "runs" / "again" / "log" / "round_01.md").read_text(encoding="utf-8")
    assert "S-PM fetched research catalog page" in log  # the others: noted, not extracted


def test_a_pdf_is_sent_to_the_extraction_as_a_document(tmp_path, config):
    from ubs_agents.budget import BudgetGuard
    from ubs_agents.calls import AgentCaller
    from ubs_agents.research_catalog import extract
    from ubs_agents.sources import SourceRegistry

    llm = MockLLM()
    caller = AgentCaller(
        run_id="r", round_=1, config=config, llm=llm, budget=BudgetGuard(5, 5),
        registry=SourceRegistry(), spec_text="", briefing="",
    )  # fmt: skip
    pdf = FetchedDocument(SHEET, "GT-5", "application/pdf", base64.b64encode(b"%PDF").decode())
    entry, problem = extract(caller, pdf, "S-PE", date(2026, 12, 19))
    assert problem is None and entry is not None and entry.pdf
    block = llm.requests[-1].messages[0]["content"][0]
    assert block["type"] == "document"
    assert block["source"]["media_type"] == "application/pdf"


# ------------------------------------------------------------------ worst case and prices


def _pdf_b64(pages: int, size: int) -> str:
    body = b"%PDF-1.7\n" + b"1 0 obj << /Type /Page /Parent 2 0 R >> endobj\n" * pages
    body += b"2 0 obj << /Type /Pages /Count 1 >> endobj\n"
    return base64.b64encode(body + b"\0" * (size - len(body))).decode()


def test_a_retry_with_a_pdf_is_priced_by_its_pages(config: AgentConfig) -> None:
    data = _pdf_b64(pages=10, size=2_300_000)  # about 3.1M characters of base64
    assert len(data) > 3_000_000 and pdf_pages(data) == 10
    fetched = {
        "type": "web_fetch_tool_result",
        "tool_use_id": "f1",
        "content": {
            "type": "web_fetch_result",
            "url": SHEET,
            "content": {
                "type": "document",
                "source": {"type": "base64", "media_type": "application/pdf", "data": data},
            },
        },
    }
    messages = (
        {"role": "user", "content": [{"type": "text", "text": "x" * 30_000}]},
        {"role": "assistant", "content": [fetched]},
        {"role": "user", "content": "Your submission was rejected: ..."},
    )
    assert content_tokens(list(messages), config) == pytest.approx(10_000 + 30_000, rel=0.01)
    retry = LLMRequest(
        round=3, agent_id="S-PE", role="process_engineer", stage="proposals",
        model="claude-sonnet-5-5", max_tokens=16000, system=("s" * 60_000,), messages=messages,
        submit_tool=ToolSpec("submit", "s", {}), effort="high", attempt=2,
    )  # fmt: skip
    assert worst_case_usd(retry, config) < 0.5  # counted by characters it was over $6
    # Without page objects, the size decides (one page per 100 kB).
    assert pdf_pages(base64.b64encode(b"\0" * 1_000_000).decode()) == 10


def test_haiku_costs_more_above_100k_prompt_tokens(config: AgentConfig) -> None:
    short = Usage(input_tokens=90_000, output_tokens=1_000)
    long = Usage(input_tokens=150_000, output_tokens=1_000)
    assert cost_usd(short, "claude-haiku-5-5", config) == pytest.approx(0.0095)
    assert cost_usd(long, "claude-haiku-5-5", config) == pytest.approx(0.0775)
    assert cost_usd(long, "claude-sonnet-5-5", config) == pytest.approx(0.31)  # flat


# ------------------------------------------------------------------ models per role and stage


def test_models_per_role_and_stage(tmp_path, config: AgentConfig) -> None:
    llm = MockLLM()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="models")
    used = {(r.round, r.agent_id, r.stage): r.model for r in llm.requests if r.attempt == 1}
    haiku, sonnet = "claude-haiku-5-5", "claude-sonnet-5-5"
    assert used[(2, "S-PM", "triage")] == haiku
    assert used[(1, "S-PM", "research_plan")] == haiku
    assert used[(1, "S-CTRL", "proposals")] == haiku
    assert used[(1, "S-PM", "proposals")] == sonnet
    assert used[(1, "S-PM", "decision")] == sonnet
    assert used[(1, "S-PE", "proposals")] == sonnet
    assert used[(1, "S-OT", "proposals")] == sonnet
    ctrl = next(r for r in llm.requests if r.agent_id == "S-CTRL" and r.stage == "proposals")
    assert ctrl.web_searches > 0  # Haiku gets the basic web tools

    data = config.model_dump()
    data["models"]["stages"] = {"project_manager": {"triage_x": haiku}}
    with pytest.raises(ValidationError, match="unknown stage"):
        AgentConfig.model_validate(data)
    data = config.model_dump()
    data["models"]["roles"] = {"controller": "claude-unpriced"}
    with pytest.raises(ValidationError, match="no price configured"):
        AgentConfig.model_validate(data)


# ------------------------------------------------------------------ notebook upkeep


def test_the_briefing_numbers_the_notebook() -> None:
    text = notebook_text(Notebook(plan=["Order pelleting"], open_questions=["Hall price?"]))
    assert "- [P1] Order pelleting" in text and "- [O1] Hall price?" in text


def test_closed_items_leave_the_notebook() -> None:
    notebook = Notebook(plan=["a", "b", "c"], open_questions=["q1", "q2"])
    work = RoundWork()
    work.submission = DecisionSubmission(
        close_plan=[
            NotebookClosure(item="P2", reason="done"),
            NotebookClosure(item="P9", reason="x"),
        ],
        close_questions=[NotebookClosure(item="[O1]", reason="answered: 1,000 EUR/m2")],
    )
    after, closed = apply_closures(notebook, work)
    assert after.plan == ["a", "c"] and after.open_questions == ["q2"]
    assert closed == ["P2 (done): b", "O1 (answered: 1,000 EUR/m2): q1"]


def test_the_project_manager_closes_items_and_the_notebook_keeps_its_caps(tmp_path, config):
    plan = [f"plan item {i}" for i in range(1, 13)]
    questions = [f"question {i}" for i in range(1, 13)]

    def big_notebook(request: LLMRequest) -> dict[str, Any]:
        nb = request.meta["notebook"]
        return {
            "plan": plan,
            "open_questions": questions,
            "assumptions": [],
            "decisions": nb["decisions"],
        }

    def closing(request: LLMRequest) -> dict[str, Any]:
        answer = MockLLM()._default_decision(request)
        answer["close_plan"] = [{"item": "P1", "reason": "done"}, {"item": "P12", "reason": "x"}]
        answer["close_questions"] = [{"item": "O2", "reason": "answered"}]
        return answer

    llm = MockLLM(
        overrides={
            (1, None, "notebook"): big_notebook,
            (2, "S-PM", "decision"): closing,
        }
    )
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=2, seed=1, max_usd=20, run_id="nb")
    first = Notebook.model_validate(store.get_round("nb", 1).notebook)  # type: ignore[union-attr]
    assert first.plan == plan[:10] and first.open_questions == questions[:10]  # capped
    assert any(r.round == 1 and r.stage == "notebook" and r.attempt == 2 for r in llm.requests)
    # Round 2: the decision names P12, which does not exist (10 items): sent back once.
    retry = next(
        r for r in llm.requests if r.round == 2 and r.stage == "decision" and r.attempt == 2
    )
    assert "'P12' is not a plan item (P1-P10)" in retry.messages[-1]["content"][0]["content"]
    decision_task = next(
        r for r in llm.requests if r.round == 2 and r.stage == "decision" and r.attempt == 1
    ).messages[0]["content"][-1]["text"]
    assert "at most 10 plan items and 10 open questions" in " ".join(decision_task.split())
    assert "there are none in this simulation" in decision_task
    log = (tmp_path / "runs" / "nb" / "log" / "round_02.md").read_text(encoding="utf-8")
    assert "notebook: the project manager closed P1 (done): plan item 1" in log


# ------------------------------------------------------------------ small fixes


def test_a_resumed_round_is_not_the_first_round_of_the_run(tmp_path, config) -> None:
    llm = MockLLM()
    orchestrator, store, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="later")
    orchestrator.resume("later", None, 2)
    assert store.get_round("later", 1).mode_reason == "first round of the run"  # type: ignore[union-attr]
    assert store.get_round("later", 2).mode_reason != "first round of the run"  # type: ignore[union-attr]
    assert any(r.round == 2 and r.stage == "triage" for r in llm.requests)


def test_the_research_plan_states_its_caps_first(tmp_path, config) -> None:
    llm = MockLLM()
    orchestrator, _, _ = make_orchestrator(tmp_path, config, llm)
    orchestrator.start(SCENARIO, rounds=1, seed=1, max_usd=20, run_id="caps")
    task = next(r for r in llm.requests if r.stage == "research_plan").messages[0]["content"][-1]
    first_lines = " ".join(task["text"].split("\n")[1:3])
    limits = config.limits
    assert (
        f"LIMITS (a plan over them is sent back): at most {limits.max_research_tasks} tasks in "
        f"total, and at most {limits.max_research_tasks_per_agent} tasks per member"
    ) in first_lines


def test_the_catalog_files_round_trip(tmp_path: Path) -> None:
    catalog = ResearchCatalog(tmp_path)
    entry = _entry(SHEET)
    catalog.save(entry)
    assert ResearchCatalog.load(tmp_path).get(SHEET) == entry
    renamed = entry.model_copy(update={"supplier": "Other", "id": entry_id(SHEET, "Other", "GT-5")})
    catalog.save(renamed)  # same page, new id: the old file goes
    assert [p.name for p in tmp_path.glob("*.yaml")] == [f"{renamed.id}.yaml"]
