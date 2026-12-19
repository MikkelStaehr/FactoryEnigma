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


def worst_case_usd(request: LLMRequest, config: AgentConfig) -> float:
    """Upper bound used before a call, priced the way the API bills a call with server
    tools (checked against the diagnostic calls of 19-12-2026):

    - the system blocks and the tools are written to the 1-hour cache, the messages to
      the 5-minute cache (the automatic breakpoint);
    - the web tools' own definitions are part of the cached prefix;
    - every allowed search and fetch returns a full-size result (``estimates``), written
      to the 5-minute cache;
    - after each of them the server-side tool loop takes another step, which reads
      everything so far from the cache;
    - the full max_tokens output, and the fee of every allowed search.
    """
    price = config.price(request.model)
    p = config.pricing
    per_token = config.estimates.chars_per_token
    est = config.estimates
    uses = request.web_searches + request.web_fetches
    prefix = sum(len(s) for s in request.system) + len(str(request.submit_tool.input_schema))
    system = prefix / per_token + (est.web_tool_tokens if uses else 0)
    messages = len(repr(request.messages)) / per_token
    web = request.web_searches * est.tokens_per_web_search
    web += request.web_fetches * est.tokens_per_web_fetch
    # Step k (after the k-th web use) reads the prompt and the first k results.
    reads = uses * (system + messages) + (web / uses) * uses * (uses + 1) / 2 if uses else 0.0
    input_usd = (
        system * price.input * p.cache_write_multiplier_1h
        + (messages + web) * price.input * p.cache_write_multiplier_5m
        + reads * price.cache_read
    ) / _PER_MTOK
    output_usd = request.max_tokens * price.output / _PER_MTOK
    search_usd = request.web_searches * p.web_search_per_1000 / 1000
    return input_usd + output_usd + search_usd
