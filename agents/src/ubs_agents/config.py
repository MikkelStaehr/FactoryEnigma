"""Agent-team configuration, loaded from YAML (default: the packaged config.yaml)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ubs_sim.enums import StaffRole
from ubs_sim.figure import Confidence

DEFAULT_CONFIG = Path(__file__).with_name("config.yaml")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# The stages of an agent's calls (the `stage` of AgentCaller.call), for models and effort
# per role and stage.
AGENT_STAGES = (
    "triage",
    "research_plan",
    "proposals",
    "discussion",
    "replies",
    "risk",
    "decision",
    "review",
    "retro",
)


def _check_stages(field: str, v: dict[StaffRole, dict[str, str]]) -> None:
    for role, stages in v.items():
        unknown = sorted(set(stages) - set(AGENT_STAGES))
        if unknown:
            raise ValueError(
                f"{field}.{role.value}: unknown stage(s) {unknown}; use {', '.join(AGENT_STAGES)}"
            )


class ModelsConfig(_Model):
    default: str
    summarizer: str
    roles: dict[StaffRole, str] = {}  # a role's model for all its stages
    # Per role and stage, over the role's model, e.g. {project_manager: {triage: haiku}}.
    stages: dict[StaffRole, dict[str, str]] = {}

    @field_validator("stages")
    @classmethod
    def _known_stages(cls, v: dict[StaffRole, dict[str, str]]) -> dict[StaffRole, dict[str, str]]:
        _check_stages("models.stages", v)
        return v

    def all(self) -> set[str]:
        models = {self.default, self.summarizer, *self.roles.values()}
        return models | {m for stages in self.stages.values() for m in stages.values()}


class EffortConfig(_Model):
    research_plan: str
    proposals: str
    discussion: str
    decision: str
    review: str
    retro: str  # the project manager's campaign retro
    summarizer: str
    covered_research: str  # research calls the catalog covers (else as for the role)
    # Per role and stage, over the stage's effort, e.g. {process_engineer: {proposals: high}}.
    roles: dict[StaffRole, dict[str, str]] = {}

    @field_validator("roles")
    @classmethod
    def _known_stages(cls, v: dict[StaffRole, dict[str, str]]) -> dict[StaffRole, dict[str, str]]:
        _check_stages("effort.roles", v)
        return v

    def for_call(self, role: StaffRole | None, stage: str, default: str | None) -> str | None:
        """The effort of one call: the role's own setting for the stage, else ``default``."""
        if role is None:
            return default
        return self.roles.get(role, {}).get(stage, default)


class Limits(_Model):
    max_usd_per_round: float
    decision_reserve_usd: float  # kept free for the decision, the review and the log
    discussion_reserve_usd: float  # research also leaves this, so the discussion runs
    review_reserve_usd: float  # the decision leaves this for the controller's review
    retro_reserve_usd: float  # kept free in addition in a campaign's retro round
    max_web_searches_per_agent: int
    max_web_fetches_per_agent: int
    max_research_tasks: int
    max_research_tasks_per_agent: int
    max_exchanges: int
    risk_challenges: int
    notebook_max_tokens: int
    notebook_max_plan: int
    notebook_max_open_questions: int
    notebook_max_facts: int  # known facts, the agent config's known_facts included
    notebook_max_lessons: int  # lessons from the campaign retros (not plan items)
    retro_max_points: int  # points in a campaign retro, all three lists together
    catalog_briefing_entries: int
    catalog_briefing_figures: int
    catalog_max_tokens: int  # output cap of one research catalog extract
    # Research the catalog already covers: every task of the member is on a step with at
    # least this many catalog pages with figures -> the smaller quota and effort below.
    catalog_covered_entries: int
    covered_web_searches: int
    covered_web_fetches: int
    proposals_max_tokens: int  # output cap of a research (proposals) call
    catalog_max_products: int  # products kept from one page
    consultant_tokens_per_hour: int
    max_continuations: int
    agent_max_tokens: int
    summarizer_max_tokens: int
    log_max_tokens: int  # output cap of the month log's summarizer call
    spec_max_tokens: int
    log_max_questions: int


class Estimates(_Model):
    chars_per_token: float
    tokens_per_web_search: int
    tokens_per_web_fetch: int
    web_tool_tokens: int
    tokens_per_pdf_page: int  # a PDF in the conversation is priced by its pages


# web_search_20260209 / web_fetch_20260209 filter results with code (dynamic
# filtering); the older versions return the results as they are.
SearchTool = Literal["web_search_20260209", "web_search_20250305"]
FetchTool = Literal["web_fetch_20260209", "web_fetch_20250910"]


class WebTools(_Model):
    search: SearchTool
    fetch: FetchTool
    fetch_max_content_tokens: int | None = None  # cap on one fetched page in the context
    models: list[str]


class PriceCatalogConfig(_Model):
    """`ubs-agents build-price-catalog`: one call per equipment category."""

    model: str
    effort: str
    web_searches: int  # per category call
    web_fetches: int
    max_tokens: int
    max_items: int  # priced items per category
    max_usd: float  # default cap for one build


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


class LongContextPrice(_Model):
    """A higher price per million tokens for prompts above ``above_tokens``."""

    above_tokens: int
    input: float
    output: float
    cache_read: float


class ModelPrice(_Model):
    input: float
    output: float
    cache_read: float
    long_context: LongContextPrice | None = None

    def for_prompt(self, prompt_tokens: float) -> ModelPrice:
        """The price that applies to a prompt of this size."""
        long = self.long_context
        if long is None or prompt_tokens <= long.above_tokens:
            return self
        return ModelPrice(input=long.input, output=long.output, cache_read=long.cache_read)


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
    # Minutes the steering committee has to answer before the controller's rejection
    # stands (None: wait as long as it takes); --steer-timeout overrides it
    steering_timeout_minutes: float | None = Field(default=60, ge=0)
    always_full_rounds: list[int] = []
    full_round_events: list[str] = []
    # Share of an estimated price kept free in the capex budget until delivery.
    estimate_reserve: dict[Confidence, float]
    suppliers: list[Supplier] = []
    # Known facts every run's notebook keeps (shown first under "Known facts").
    known_facts: list[str] = []
    price_catalog: PriceCatalogConfig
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

    @model_validator(mode="after")
    def _every_model_priced(self) -> AgentConfig:
        used = self.models.all() | {self.price_catalog.model}
        missing = sorted(used - set(self.pricing.models))
        if missing:
            raise ValueError(f"no price configured for model(s) {missing}")
        return self

    def model_for(self, role: StaffRole, stage: str | None = None) -> str:
        """The model of a role's call: per role and stage, else per role, else default."""
        if stage is not None:
            by_stage = self.models.stages.get(role, {}).get(stage)
            if by_stage:
                return by_stage
        return self.models.roles.get(role, self.models.default)

    def price(self, model: str) -> ModelPrice:
        try:
            return self.pricing.models[model]
        except KeyError as exc:
            raise ValueError(f"no price configured for model {model!r}") from exc
