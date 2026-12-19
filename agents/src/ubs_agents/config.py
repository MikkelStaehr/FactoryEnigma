"""Agent-team configuration, loaded from YAML (default: the packaged config.yaml)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from ubs_sim.enums import StaffRole
from ubs_sim.figure import Confidence

DEFAULT_CONFIG = Path(__file__).with_name("config.yaml")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelsConfig(_Model):
    default: str
    summarizer: str
    roles: dict[StaffRole, str] = {}


class EffortConfig(_Model):
    research_plan: str
    proposals: str
    discussion: str
    decision: str
    review: str
    summarizer: str


class Limits(_Model):
    max_usd_per_round: float
    decision_reserve_usd: float
    max_web_searches_per_agent: int
    max_web_fetches_per_agent: int
    max_research_tasks: int
    max_research_tasks_per_agent: int
    max_exchanges: int
    risk_challenges: int
    notebook_max_tokens: int
    consultant_tokens_per_hour: int
    max_continuations: int
    agent_max_tokens: int
    summarizer_max_tokens: int
    spec_max_tokens: int
    log_max_questions: int


class Estimates(_Model):
    chars_per_token: float
    tokens_per_web_search: int
    tokens_per_web_fetch: int
    web_tool_tokens: int


# web_search_20260209 / web_fetch_20260209 filter results with code (dynamic
# filtering); the older versions return the results as they are.
SearchTool = Literal["web_search_20260209", "web_search_20250305"]
FetchTool = Literal["web_fetch_20260209", "web_fetch_20250910"]


class WebTools(_Model):
    search: SearchTool
    fetch: FetchTool
    fetch_max_content_tokens: int | None = None  # cap on one fetched page in the context
    models: list[str]


class Supplier(_Model):
    """A supplier website shown in the briefing, so agents can fetch it directly."""

    name: str
    url: str
    offers: str  # what the supplier makes that matters here (process steps)

    @field_validator("url")
    @classmethod
    def _https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("supplier url must start with https://")
        return v


class ModelPrice(_Model):
    input: float
    output: float
    cache_read: float


class Pricing(_Model):
    models: dict[str, ModelPrice]
    cache_write_multiplier_5m: float
    cache_write_multiplier_1h: float
    web_search_per_1000: float


class AgentConfig(_Model):
    models: ModelsConfig
    effort: EffortConfig
    limits: Limits
    estimates: Estimates
    web_tools: WebTools
    refusal_fallback_models: list[str] = []
    log_language: Literal["da", "en"] = "da"
    always_full_rounds: list[int] = []
    full_round_events: list[str] = []
    # Share of an estimated price kept free in the capex budget until delivery.
    estimate_reserve: dict[Confidence, float]
    suppliers: list[Supplier] = []
    pricing: Pricing

    @field_validator("estimate_reserve")
    @classmethod
    def _every_confidence(cls, v: dict[str, float]) -> dict[str, float]:
        missing = {"low", "medium", "high"} - set(v)
        if missing:
            raise ValueError(f"estimate_reserve needs a share for {sorted(missing)}")
        if any(not 0 <= share < 1 for share in v.values()):
            raise ValueError("estimate_reserve shares must be in [0, 1)")
        return v

    @classmethod
    def load(cls, path: str | Path | None = None) -> AgentConfig:
        data = yaml.safe_load(Path(path or DEFAULT_CONFIG).read_text(encoding="utf-8"))
        return cls.model_validate(data)

    def model_for(self, role: StaffRole) -> str:
        return self.models.roles.get(role, self.models.default)

    def price(self, model: str) -> ModelPrice:
        try:
            return self.pricing.models[model]
        except KeyError as exc:
            raise ValueError(f"no price configured for model {model!r}") from exc
