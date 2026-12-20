"""Shared fixtures: config, scenario, a JSON store and an orchestrator on the mock LLM."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from ubs_agents.config import AgentConfig
from ubs_agents.llm.mock import MockLLM
from ubs_agents.orchestrator import Orchestrator
from ubs_agents.store.jsonstore import JsonStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIO = REPO_ROOT / "data" / "greenfield_start.yaml"

DA_HEADINGS = [
    "## Beslutninger",
    "## Afviste beslutninger",
    "## Research",
    "## Undringer og åbne spørgsmål",
    "## Spørgsmål til UBS",
    "## Uenigheder",
    "## Kilder",
    "## Estimater",
    "## Personale",
    "## Runderapport",
    "## Omkostninger",
]


@pytest.fixture
def config() -> AgentConfig:
    return AgentConfig.load()


@pytest.fixture
def lean_config(config: AgentConfig) -> AgentConfig:
    """Small, predictable worst cases: no web tools, short outputs."""
    lean = config.model_copy(deep=True)
    lean.limits.agent_max_tokens = 1000
    lean.limits.summarizer_max_tokens = 1000
    lean.limits.proposals_max_tokens = 1000
    lean.limits.max_web_searches_per_agent = 0
    lean.limits.max_web_fetches_per_agent = 0
    lean.estimates.chars_per_token = 8.0
    return lean


def make_orchestrator(
    tmp_path: Path, config: AgentConfig, llm: MockLLM | None = None
) -> tuple[Orchestrator, JsonStore, MockLLM]:
    llm = llm or MockLLM()
    store = JsonStore(tmp_path / "runs")
    return Orchestrator(config=config, llm=llm, store=store, runs_dir=tmp_path / "runs"), store, llm


def scenario_with_staff(
    tmp_path: Path, add: list[dict[str, Any]] | None = None, remove: list[str] | None = None
) -> Path:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["staff"] = [s for s in data["staff"] if s["id"] not in (remove or [])]
    data["staff"] += add or []
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path
