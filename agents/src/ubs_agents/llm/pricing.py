"""Cost of agent calls in USD, from usage and the configured price table."""

from __future__ import annotations

from ubs_agents.config import AgentConfig
from ubs_agents.llm.types import LLMRequest, Usage

_PER_MTOK = 1_000_000


def cost_usd(usage: Usage, model: str, config: AgentConfig) -> float:
    price = config.price(model)
    p = config.pricing
    tokens = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_5m_tokens * price.input * p.cache_write_multiplier_5m
        + usage.cache_write_1h_tokens * price.input * p.cache_write_multiplier_1h
    ) / _PER_MTOK
    return tokens + usage.web_search_requests * p.web_search_per_1000 / 1000


def estimate_input_tokens(request: LLMRequest, config: AgentConfig) -> int:
    """Rough upper estimate of the input tokens of a request (no API call)."""
    chars = sum(len(s) for s in request.system)
    chars += len(repr(request.messages))
    chars += len(str(request.submit_tool.input_schema))
    return int(chars / config.estimates.chars_per_token)


def worst_case_usd(request: LLMRequest, config: AgentConfig) -> float:
    """Upper bound used before a call: all input uncached and written to cache,
    full max_tokens output, every allowed web search with its results."""
    price = config.price(request.model)
    p = config.pricing
    input_tokens = estimate_input_tokens(request, config)
    input_tokens += (
        request.web_searches + request.web_fetches
    ) * config.estimates.tokens_per_web_search
    input_usd = input_tokens * price.input * p.cache_write_multiplier_1h / _PER_MTOK
    output_usd = request.max_tokens * price.output / _PER_MTOK
    search_usd = request.web_searches * p.web_search_per_1000 / 1000
    return input_usd + output_usd + search_usd
