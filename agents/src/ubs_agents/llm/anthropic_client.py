"""Anthropic Messages API client for agent calls.

A manual loop: one request, resumed on ``pause_turn`` (long server-tool turns), until
the model calls the submit tool or ends its turn. Server tools (web search, web
fetch) run on Anthropic's side; the submit tool is the only client tool.
"""

from __future__ import annotations

import re
from typing import Any

import anthropic

from ubs_agents.config import AgentConfig
from ubs_agents.llm.types import (
    AccountBlocked,
    FetchedDocument,
    LLMError,
    LLMRequest,
    LLMResult,
    ToolCall,
    Usage,
    WebResult,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


# A 400 or 429 whose message says the account is out of credit, quota or its usage limit
# (e.g. "You have reached your specified API usage limits", "Your credit balance is too
# low"). A plain 429 rate limit is not: the SDK retries it, and the call fails alone.
_ACCOUNT_MESSAGE = re.compile(
    r"usage limit|spend(ing)? limit|credit balance|billing|quota|purchase credits", re.I
)


def account_block_reason(status: int, message: str) -> str | None:
    """Why the API refuses the account itself, or None for an error of this request."""
    if status == 401:
        return "authentication failed (check ANTHROPIC_API_KEY)"
    if status == 403:
        return "permission denied for this API key"
    if status in (400, 402, 429) and _ACCOUNT_MESSAGE.search(message):
        return "the account's usage limit, quota or billing"
    return None


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_kwargs(request: LLMRequest, messages: list[Any], config: AgentConfig) -> dict[str, Any]:
    """Request parameters for ``messages.create`` (pure; unit-tested without network)."""
    tools: list[dict[str, Any]] = []
    if request.model in config.web_tools.models:
        if request.web_searches > 0:
            tools.append(
                {
                    "type": config.web_tools.search,
                    "name": "web_search",
                    "max_uses": request.web_searches,
                }
            )
        if request.web_fetches > 0:
            fetch: dict[str, Any] = {
                "type": config.web_tools.fetch,
                "name": "web_fetch",
                "max_uses": request.web_fetches,
            }
            if config.web_tools.fetch_max_content_tokens:
                fetch["max_content_tokens"] = config.web_tools.fetch_max_content_tokens
            tools.append(fetch)
    tools.append(
        {
            "name": request.submit_tool.name,
            "description": request.submit_tool.description,
            "input_schema": request.submit_tool.input_schema,
        }
    )
    # Stable prefix first: system blocks cached for an hour (tools render before them
    # and are cached with them). The automatic breakpoint caches the messages for the
    # steps of a call with web tools; a call without them is one step, and its messages
    # would be written to the cache (at 1.25x) and not read again.
    system = [
        {"type": "text", "text": text, "cache_control": {"type": "ephemeral", "ttl": "1h"}}
        for text in request.system[:2]
        if text  # the API rejects empty text blocks
    ]
    kwargs: dict[str, Any] = {
        "model": request.model,
        "max_tokens": request.max_tokens,
        "system": system,
        "messages": messages,
        "tools": tools,
        "tool_choice": {"type": "auto"},
    }
    if request.web_searches or request.web_fetches:
        kwargs["cache_control"] = {"type": "ephemeral"}
    if request.effort:
        kwargs["output_config"] = {"effort": request.effort}
    if request.model in config.refusal_fallback_models:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"
    return kwargs


def usage_from(raw: Any) -> Usage:
    creation = _get(raw, "cache_creation")
    if creation is not None:
        write_5m = _get(creation, "ephemeral_5m_input_tokens") or 0
        write_1h = _get(creation, "ephemeral_1h_input_tokens") or 0
    else:  # no breakdown: price every cache write at the 1-hour rate (conservative)
        write_5m, write_1h = 0, _get(raw, "cache_creation_input_tokens") or 0
    server = _get(raw, "server_tool_use")
    return Usage(
        input_tokens=_get(raw, "input_tokens") or 0,
        output_tokens=_get(raw, "output_tokens") or 0,
        cache_write_5m_tokens=write_5m,
        cache_write_1h_tokens=write_1h,
        cache_read_tokens=_get(raw, "cache_read_input_tokens") or 0,
        web_search_requests=(_get(server, "web_search_requests") or 0) if server else 0,
        web_fetch_requests=(_get(server, "web_fetch_requests") or 0) if server else 0,
    )


def parse_content(content: list[Any]) -> tuple[str, list[ToolCall], list[WebResult]]:
    """Text, client tool calls and every web result URL in a response's content."""
    texts: list[str] = []
    calls: list[ToolCall] = []
    web: list[WebResult] = []
    for block in content:
        kind = _get(block, "type")
        if kind == "text":
            texts.append(_get(block, "text") or "")
            for citation in _get(block, "citations") or []:
                url = _get(citation, "url")
                if url:
                    web.append(WebResult(url=url, title=_get(citation, "title"), kind="citation"))
        elif kind == "tool_use":
            calls.append(
                ToolCall(
                    id=_get(block, "id"), name=_get(block, "name"), input=_get(block, "input") or {}
                )
            )
        elif kind == "web_search_tool_result":
            results = _get(block, "content")
            if isinstance(results, list):  # an error is a single object, not a list
                for item in results:
                    url = _get(item, "url")
                    if url:
                        web.append(WebResult(url=url, title=_get(item, "title"), kind="search"))
        elif kind == "web_fetch_tool_result":
            result = _get(block, "content")
            url = _get(result, "url")
            if url:
                document = _get(result, "content")
                web.append(WebResult(url=url, title=_get(document, "title"), kind="fetch"))
    return "\n".join(t for t in texts if t), calls, web


# The raw server-tool blocks (web search, web fetch and the code that dynamic filtering
# runs) are kept in the message record, trimmed: opaque encrypted fields are dropped and
# long texts (fetched pages) cut, so the JSONL stays readable.
_DROP_KEYS = {"encrypted_content", "encrypted_index", "signature"}
_MAX_TEXT = 800
_MAX_ITEMS = 25


def _trim(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _trim(v) for k, v in value.items() if k not in _DROP_KEYS and v is not None}
    if isinstance(value, list):
        kept = [_trim(v) for v in value[:_MAX_ITEMS]]
        if len(value) > _MAX_ITEMS:
            kept.append(f"... {len(value) - _MAX_ITEMS} more")
        return kept
    if isinstance(value, str) and len(value) > _MAX_TEXT:
        return f"{value[:_MAX_TEXT]}... ({len(value)} chars)"
    return value


def _plain(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return block
    dump = getattr(block, "model_dump", None)
    return dump(mode="json") if dump else {"type": _get(block, "type")}


def _is_server_tool_block(kind: str | None) -> bool:
    # server_tool_use: a call the model made; *_tool_result: what the server returned
    # (web_search_tool_result, web_fetch_tool_result, code_execution_tool_result, ...).
    return kind == "server_tool_use" or (kind or "").endswith("_tool_result")


def web_tool_log(content: list[Any]) -> list[dict[str, Any]]:
    """Every server-tool call and result in a response's content, raw but trimmed."""
    return [_trim(_plain(b)) for b in content if _is_server_tool_block(_get(b, "type"))]


def web_errors(log: list[dict[str, Any]]) -> list[str]:
    """One line per failed server-tool call in a ``web_tool_log``: the error code (or the
    exit code and stderr of filtering code) and the query or URL it was for."""
    calls = {b.get("id"): b for b in log if b.get("type") == "server_tool_use"}
    out = []
    for block in log:
        kind = block.get("type") or ""
        if not kind.endswith("_tool_result"):
            continue
        call = calls.get(block.get("tool_use_id")) or {}
        name = call.get("name") or kind.removesuffix("_tool_result")
        args = call.get("input") or {}
        what = args.get("query") or args.get("url") or ""
        what = f" ({what})" if what else ""
        result = block.get("content")
        if isinstance(result, dict) and result.get("error_code"):
            out.append(f"{name}: {result['error_code']}{what}")
        elif isinstance(result, dict) and result.get("return_code") not in (None, 0):
            # The last line of a traceback says what went wrong.
            lines = [line.strip() for line in str(result.get("stderr") or "").splitlines()]
            last = next((line for line in reversed(lines) if line), "")[:300]
            out.append(f"{name}: exit {result['return_code']}{what}: {last}".rstrip(": "))
    return out


def fetched_documents(content: list[Any]) -> list[FetchedDocument]:
    """The pages and PDFs web_fetch returned, in full (not kept in the message record)."""
    documents = []
    for block in content:
        if _get(block, "type") != "web_fetch_tool_result":
            continue
        result = _get(block, "content")
        document = _get(result, "content")
        source = _get(document, "source")
        url = _get(result, "url")
        if not url or source is None:
            continue  # an error result
        pdf = _get(source, "type") == "base64"
        documents.append(
            FetchedDocument(
                url=url,
                title=_get(document, "title"),
                media_type=_get(source, "media_type")
                or ("application/pdf" if pdf else "text/plain"),
                data=_get(source, "data") or "",
            )
        )
    return documents


def search_queries(content: list[Any]) -> list[str]:
    """The queries of every web_search the model ran (server tool calls)."""
    queries = []
    for block in content:
        if _get(block, "type") == "server_tool_use" and _get(block, "name") == "web_search":
            query = _get(_get(block, "input") or {}, "query")
            if query:
                queries.append(str(query))
    return queries


class AnthropicLLM:
    cache_namespace = "anthropic"

    def __init__(self, config: AgentConfig, client: anthropic.Anthropic | None = None) -> None:
        self.config = config
        self.client = client or anthropic.Anthropic(max_retries=4, timeout=600.0)

    def _create(self, kwargs: dict[str, Any]) -> Any:
        try:
            if "betas" in kwargs:
                return self.client.beta.messages.create(**kwargs)
            return self.client.messages.create(**kwargs)
        except anthropic.APIStatusError as exc:
            reason = account_block_reason(exc.status_code, exc.message)
            if reason:
                raise AccountBlocked(
                    f"the API refuses the account: {reason} (HTTP {exc.status_code}: {exc.message})"
                ) from exc
            if isinstance(exc, anthropic.BadRequestError):
                raise LLMError(f"bad request: {exc.message}") from exc
            if isinstance(exc, anthropic.RateLimitError):
                raise LLMError(f"rate limited after retries: {exc.message}") from exc
            raise LLMError(f"API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"connection error: {exc}") from exc

    def complete(self, request: LLMRequest) -> LLMResult:
        messages = list(request.messages)
        usage = Usage()
        content: list[Any] = []
        calls = 0
        response: Any = None
        for _ in range(1 + self.config.limits.max_continuations):
            response = self._create(build_kwargs(request, messages, self.config))
            calls += 1
            usage = usage + usage_from(response.usage)
            content.extend(response.content)
            if response.stop_reason != "pause_turn":
                break
            # Resume the paused server-tool turn: send it back as is, no new user turn.
            messages = [*messages, {"role": "assistant", "content": response.content}]
        text, tool_calls, web = parse_content(content)
        conversation = [*messages, {"role": "assistant", "content": response.content}]
        return LLMResult(
            text=text,
            tool_calls=tool_calls,
            web_results=web,
            usage=usage,
            stop_reason=response.stop_reason,
            model=response.model,
            conversation=conversation,
            api_calls=calls,
            queries=search_queries(content),
            web_log=web_tool_log(content),
            documents=fetched_documents(content),
        )
