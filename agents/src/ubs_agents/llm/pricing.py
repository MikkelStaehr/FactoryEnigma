"""Cost of agent calls in USD, from usage and the configured price table."""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

from ubs_agents.config import AgentConfig, ModelPrice
from ubs_agents.llm.types import LLMRequest, Usage

_PER_MTOK = 1_000_000

# A page object in a PDF. Compressed object streams can hide them; then the size decides.
_PDF_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_PDF_BYTES_PER_PAGE = 100_000
_PDF_MAX_PAGES = 600


def cost_usd(usage: Usage, model: str, config: AgentConfig) -> float:
    """What a call cost. A model with a higher price for long prompts is priced at it
    when the call's input, summed over its steps, is above the threshold (conservative:
    one long step is enough for the API, but a call of many short steps counts too)."""
    prompt = (
        usage.input_tokens
        + usage.cache_read_tokens
        + usage.cache_write_5m_tokens
        + usage.cache_write_1h_tokens
    )
    price = config.price(model).for_prompt(prompt)
    p = config.pricing
    tokens = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_5m_tokens * price.input * p.cache_write_multiplier_5m
        + usage.cache_write_1h_tokens * price.input * p.cache_write_multiplier_1h
    ) / _PER_MTOK
    return tokens + usage.web_search_requests * p.web_search_per_1000 / 1000


def pdf_pages(data_b64: str) -> int:
    """Pages of a base64 PDF: its page objects, else its size (one page per 100 kB)."""
    try:
        raw = base64.b64decode(data_b64, validate=False)
    except (binascii.Error, ValueError):
        raw = b""
    pages = len(_PDF_PAGE.findall(raw)) or max(1, len(raw) // _PDF_BYTES_PER_PAGE)
    return min(pages, _PDF_MAX_PAGES)


def _plain(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    return dump(mode="json") if dump else str(value)


def content_tokens(value: Any, config: AgentConfig) -> float:
    """Estimated input tokens of message content, as the API counts them: text by its
    characters, a PDF by its pages, an image as one page, a search result block by the
    measured size of one search. Opaque encrypted fields are left out (the search
    block's measured size covers them)."""
    est = config.estimates
    if value is None:
        return 0.0
    if isinstance(value, bool | int | float):
        return 1.0
    if isinstance(value, str):
        return len(value) / est.chars_per_token
    if isinstance(value, list | tuple):
        return sum(content_tokens(v, config) for v in value)
    if not isinstance(value, dict):
        return content_tokens(_plain(value), config)
    if value.get("type") == "web_search_tool_result" and isinstance(value.get("content"), list):
        return float(est.tokens_per_web_search)
    source = value.get("source")
    if isinstance(source, dict) and source.get("type") == "base64":
        if source.get("media_type") == "application/pdf":
            return float(pdf_pages(str(source.get("data", ""))) * est.tokens_per_pdf_page)
        return float(est.tokens_per_pdf_page)  # an image
    return sum(
        content_tokens(v, config)
        for k, v in value.items()
        if not k.startswith("encrypted") and k != "signature"
    )


def worst_case_usd(request: LLMRequest, config: AgentConfig) -> float:
    """Upper bound used before a call, priced the way the API bills a call with server
    tools (checked against the diagnostic calls of 19-12-2026):

    - the system blocks and the tools are written to the 1-hour cache, the messages to
      the 5-minute cache (the automatic breakpoint); messages are counted by their
      content (a PDF by its pages, see ``content_tokens``);
    - the web tools' own definitions are part of the cached prefix;
    - every allowed search and fetch returns a full-size result (``estimates``), written
      to the 5-minute cache;
    - after each of them the server-side tool loop takes another step, which reads
      everything so far from the cache;
    - the full max_tokens output, and the fee of every allowed search;
    - at the long-prompt price if the prompt can grow above the model's threshold.
    """
    p = config.pricing
    est = config.estimates
    uses = request.web_searches + request.web_fetches
    prefix = sum(len(s) for s in request.system) + len(str(request.submit_tool.input_schema))
    system = prefix / est.chars_per_token + (est.web_tool_tokens if uses else 0)
    messages = content_tokens(list(request.messages), config)
    web = request.web_searches * est.tokens_per_web_search
    web += request.web_fetches * est.tokens_per_web_fetch
    price: ModelPrice = config.price(request.model).for_prompt(system + messages + web)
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
