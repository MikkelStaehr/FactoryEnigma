"""Provider-neutral request/response types for agent calls.

Every agent call has one "submit" tool: the agent researches (optionally with the
web tools) and ends by calling the submit tool with its structured answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class LLMRequest:
    round: int
    agent_id: str  # staff id, or a pseudo id such as "summarizer"
    role: str
    stage: str
    model: str
    max_tokens: int
    system: tuple[str, ...]  # cached system blocks, most stable first
    messages: tuple[Any, ...]  # API-shaped messages (may hold SDK content objects)
    submit_tool: ToolSpec
    effort: str | None = None
    web_searches: int = 0  # max_uses for web search; 0 = no web tools
    web_fetches: int = 0
    attempt: int = 1
    meta: dict[str, Any] = field(default_factory=dict)  # extra context for mocks

    def retry(self, messages: list[Any]) -> LLMRequest:
        return replace(self, messages=tuple(messages), attempt=self.attempt + 1)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class WebResult:
    url: str
    title: str | None
    kind: Literal["search", "fetch", "citation"]


@dataclass(frozen=True)
class FetchedDocument:
    """A page or PDF that web_fetch returned, in full (for the research catalog)."""

    url: str
    title: str | None
    media_type: str  # "text/plain" or "application/pdf"
    data: str  # the text, or the PDF as base64

    @property
    def is_pdf(self) -> bool:
        return self.media_type == "application/pdf"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0
    web_search_requests: int = 0
    web_fetch_requests: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(*(getattr(self, f) + getattr(other, f) for f in self.__dataclass_fields__))


@dataclass
class LLMResult:
    text: str
    tool_calls: list[ToolCall]
    web_results: list[WebResult]
    usage: Usage
    stop_reason: str
    model: str
    conversation: list[Any]  # request messages + the final assistant turn
    api_calls: int = 1
    queries: list[str] = field(default_factory=list)  # web_search queries the model ran
    # Raw server-tool blocks (calls and results, error codes included), trimmed.
    web_log: list[dict[str, Any]] = field(default_factory=list)
    documents: list[FetchedDocument] = field(default_factory=list)  # what web_fetch returned

    def submission(self, tool_name: str) -> ToolCall | None:
        return next((c for c in self.tool_calls if c.name == tool_name), None)


class LLMError(RuntimeError):
    """A provider call failed after the client's own retries."""


class AccountBlocked(LLMError):
    """The API refuses calls for the account (usage limit, authentication, permission,
    billing, quota). Every further call would fail too, so the run stops after its last
    completed round and can be resumed once the account works again."""


class LLMClient(Protocol):
    # Keeps caches of model output apart: a mock's answers must never be reused
    # by a real run (or the other way round).
    cache_namespace: str

    def complete(self, request: LLMRequest) -> LLMResult: ...
