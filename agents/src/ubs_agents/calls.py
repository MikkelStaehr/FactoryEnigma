"""One agent call: budget check, the call, cost, sources, validation and one retry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ubs_agents.budget import BudgetExceeded, BudgetGuard
from ubs_agents.config import AgentConfig
from ubs_agents.llm.anthropic_client import web_errors
from ubs_agents.llm.pricing import cost_usd, worst_case_usd
from ubs_agents.llm.types import (
    AccountBlocked,
    FetchedDocument,
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResult,
    ToolSpec,
)
from ubs_agents.roles import Agent, common_prompt, role_prompt
from ubs_agents.schemas import tool_schema
from ubs_agents.sources import RetrievedSource, SourceRegistry
from ubs_agents.store.records import MessageRecord

S = TypeVar("S", bound=BaseModel)

SUMMARIZER = "summarizer"
RESEARCH_STAGES = frozenset({"research_plan", "proposals"})


def validation_messages(exc: ValidationError) -> list[str]:
    out = []
    for error in exc.errors():
        loc = ".".join(str(p) for p in error["loc"])
        msg = str(error["msg"]).removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out[:20]


def _tools(request: LLMRequest) -> tuple[int, int]:
    """What decides a request's tool list besides the submit tool: the web tools' max_uses."""
    return request.web_searches, request.web_fetches


def _block_type(block: Any) -> str | None:
    return block.get("type") if isinstance(block, dict) else getattr(block, "type", None)


def without_thinking(messages: tuple[Any, ...]) -> tuple[Any, ...]:
    """The messages with every thinking block left out of the assistant turns."""
    out = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if message.get("role") != "assistant" or not isinstance(content, list):
            out.append(message)
            continue
        kept = [b for b in content if _block_type(b) not in ("thinking", "redacted_thinking")]
        if kept:  # a paused turn of thinking only has nothing left to send
            out.append({**message, "content": kept})
    return tuple(out)


class AgentCaller:
    """Makes the calls of one round and keeps their message records."""

    def __init__(
        self,
        *,
        run_id: str,
        round_: int,
        config: AgentConfig,
        llm: LLMClient,
        budget: BudgetGuard,
        registry: SourceRegistry,
        spec_text: str,
        briefing: str,
        research_briefing: str = "",
    ) -> None:
        self.run_id = run_id
        self.round = round_
        self.config = config
        self.llm = llm
        self.budget = budget
        self.registry = registry
        self.spec_text = spec_text
        self.briefing = briefing
        # Added to the briefing in the research calls only (the research catalog and the
        # supplier websites): the other calls do not need them.
        self.research_briefing = research_briefing
        self.records: list[MessageRecord] = []
        self.new_sources: list[RetrievedSource] = []
        self.notes: list[str] = []
        self.call_searches = 0  # web searches made so far in the current call (all attempts)
        self.call_queries: list[str] = []  # their queries
        self.call_documents: list[FetchedDocument] = []  # pages fetched in the current call

    def team_system(self) -> str:
        return f"{common_prompt()}\n\n# SPEC (compressed)\n\n{self.spec_text}"

    def max_tokens_for(self, agent: Agent) -> int:
        cap = self.config.limits.agent_max_tokens
        if agent.hours_per_month:  # consultants: output scales with paid hours
            per_hour = self.config.limits.consultant_tokens_per_hour
            cap = min(cap, max(2000, int(agent.hours_per_month * per_hour)))
        return cap

    def call(
        self,
        *,
        agent: Agent | None,
        stage: str,
        task: str,
        submission: type[S],
        tool_name: str,
        tool_description: str,
        effort: str | None,
        web: bool = False,
        reserve: float = 0.0,
        meta: dict[str, Any] | None = None,
        validate: Callable[[S], list[str]] | None = None,
        system: tuple[str, ...] | None = None,
        include_briefing: bool = True,
        max_tokens: int | None = None,
        attachments: list[dict[str, Any]] | None = None,
        model: str | None = None,
        web_searches: int | None = None,
        web_fetches: int | None = None,
        effort_override: str | None = None,
    ) -> tuple[S | None, list[str]]:
        """Run the call; on a schema or validation error retry once with the errors.

        Returns the parsed submission (possibly still with errors after the retry)
        and the remaining errors. Raises ``BudgetExceeded`` before a call that might
        not fit in the budget. ``model`` and ``max_tokens`` override the agent's (or
        the summarizer's); ``web_searches`` and ``web_fetches`` the per-agent quotas.
        """
        override_model, override_tokens = model, max_tokens
        if agent is None:
            model = self.config.models.summarizer
            max_tokens = self.config.limits.summarizer_max_tokens
            agent_id, role = SUMMARIZER, SUMMARIZER
        else:
            model = self.config.model_for(agent.role, stage)
            max_tokens = self.max_tokens_for(agent)
            agent_id, role = agent.staff_id, agent.role.value
        model = override_model or model
        if override_tokens is not None:
            max_tokens = override_tokens
        effort = effort_override or self.config.effort.for_call(
            agent.role if agent else None, stage, effort
        )
        if system is None:
            system = (self.team_system(), role_prompt(agent) if agent else "")
        web_ok = web and model in self.config.web_tools.models
        limits = self.config.limits
        searches = limits.max_web_searches_per_agent if web_searches is None else web_searches
        fetches = limits.max_web_fetches_per_agent if web_fetches is None else web_fetches
        text = self.briefing
        if stage in RESEARCH_STAGES and self.research_briefing:
            text = f"{text}\n\n{self.research_briefing}"
        content = [{"type": "text", "text": text}] if include_briefing else []
        content += attachments or []  # e.g. a document the task is about
        content.append({"type": "text", "text": task})
        request = LLMRequest(
            round=self.round,
            agent_id=agent_id,
            role=role,
            stage=stage,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=({"role": "user", "content": content},),
            submit_tool=ToolSpec(tool_name, tool_description, tool_schema(submission)),
            effort=effort,
            web_searches=searches if web_ok else 0,
            web_fetches=fetches if web_ok else 0,
            meta=meta or {},
        )
        errors: list[str] = []
        parsed: S | None = None
        self.call_searches = 0
        self.call_queries = []
        self.call_documents = []
        for attempt in (1, 2):
            fitted = self._fit_web_uses(request, reserve)
            if attempt == 2 and _tools(fitted) != _tools(request):
                # The first attempt's thinking is bound to the tool list it was made with;
                # the API refuses it with any other list. Leave it out of the retry.
                fitted = replace(fitted, messages=without_thinking(fitted.messages))
                self.notes.append(
                    f"{agent_id} {stage}: the retry has fewer web tools, so the first "
                    "attempt's thinking was left out of it"
                )
            request = fitted
            try:
                result = self.llm.complete(request)
            except AccountBlocked as exc:  # no call can succeed: stop the run
                self._record(request, None, 0.0, {"error": str(exc), "account_blocked": True})
                raise
            except LLMError as exc:
                self._record(request, None, 0.0, {"error": str(exc)})
                self.notes.append(f"{agent_id} {stage}: call failed ({exc})")
                if attempt == 1:
                    return None, [str(exc)]
                # The retry failed: keep the first answer, as after a retry that did not
                # fix it (the caller handles its remaining errors).
                self.notes.append(f"{agent_id} {stage}: the first attempt's answer is used")
                return parsed, errors
            # A refusal fallback may have served the call with another model.
            served = result.model if result.model in self.config.pricing.models else request.model
            cost = cost_usd(result.usage, served, self.config)
            self.budget.charge(cost)
            self.new_sources += self.registry.add(result.web_results, self.round, agent_id)
            self.call_searches += result.usage.web_search_requests
            self.call_queries += result.queries
            self.call_documents += result.documents
            parsed, errors, followup = self._check(result, submission, tool_name, validate)
            content_record: dict[str, Any] = {"task": task if attempt == 1 else "(retry)"}
            if request.effort:
                content_record["effort"] = request.effort
            content_record["submission"] = (
                parsed.model_dump(mode="json") if parsed is not None else result.text[:4000]
            )
            if errors:
                content_record["errors"] = errors
            if result.web_log:
                content_record["web"] = result.web_log
                failed = web_errors(result.web_log)
                if failed:
                    content_record["web_errors"] = failed
                    shown = "; ".join(dict.fromkeys(failed))
                    self.notes.append(
                        f"{agent_id} {stage}: {len(failed)} web tool error(s): {shown[:400]}"
                    )
            self._record(request, result, cost, content_record)
            if not errors or attempt == 2:
                break
            request = request.retry([*result.conversation, followup])
        return parsed, errors

    def _fit_web_uses(self, request: LLMRequest, reserve: float) -> LLMRequest:
        """The request, with fewer web searches and fetches if the worst case of the full
        quota does not fit in the budget (fetches first, at least one search is kept).
        Raises ``BudgetExceeded`` if even that does not fit."""
        fitted = request
        while True:
            try:
                self.budget.check(worst_case_usd(fitted, self.config), reserve)
                break
            except BudgetExceeded:
                if fitted.web_fetches > 0 and fitted.web_fetches >= fitted.web_searches - 1:
                    fitted = replace(fitted, web_fetches=fitted.web_fetches - 1)
                elif fitted.web_searches > 1:
                    fitted = replace(fitted, web_searches=fitted.web_searches - 1)
                else:
                    raise
        if fitted is not request:
            self.notes.append(
                f"{request.agent_id} {request.stage}: web tools cut to {fitted.web_searches} "
                f"search(es) and {fitted.web_fetches} fetch(es) to fit the budget"
            )
        return fitted

    def _check(
        self,
        result: LLMResult,
        submission: type[S],
        tool_name: str,
        validate: Callable[[S], list[str]] | None,
    ) -> tuple[S | None, list[str], dict[str, Any]]:
        call = result.submission(tool_name)
        # Cut off at the output limit: a submission that is there may still be incomplete
        # (the tool input stops where the output stopped).
        cut = result.stop_reason == "max_tokens"
        cut_message = (
            "Your answer was cut off at the output limit before it was complete. "
            f"Call {tool_name} again with a shorter, complete answer."
        )
        if call is None:
            message = (
                cut_message
                if cut
                else (
                    f"You did not call {tool_name} (stop reason: {result.stop_reason}). "
                    f"Call {tool_name} exactly once with your complete answer."
                )
            )
            return None, [message], {"role": "user", "content": message}
        parsed: S | None = None
        try:
            parsed = submission.model_validate(call.input)
            errors = validate(parsed) if validate else []
        except ValidationError as exc:
            errors = validation_messages(exc)
        if cut:
            errors = [cut_message, *errors]
        feedback = (
            "Your submission was rejected:\n- "
            + "\n- ".join(errors)
            + f"\nFix these and call {tool_name} again with the complete corrected answer."
        )
        followup = {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "is_error": True,
                    "content": feedback,
                }
            ],
        }
        return parsed, errors, followup

    def _record(
        self, request: LLMRequest, result: LLMResult | None, cost: float, content: dict[str, Any]
    ) -> None:
        usage = result.usage if result else None
        self.records.append(
            MessageRecord(
                run_id=self.run_id,
                round=self.round,
                stage=request.stage,
                agent_id=request.agent_id,
                role=request.role,
                attempt=request.attempt,
                model=request.model,
                content=content,
                input_tokens=usage.input_tokens if usage else 0,
                output_tokens=usage.output_tokens if usage else 0,
                cache_write_tokens=(
                    usage.cache_write_5m_tokens + usage.cache_write_1h_tokens if usage else 0
                ),
                cache_read_tokens=usage.cache_read_tokens if usage else 0,
                web_search_requests=usage.web_search_requests if usage else 0,
                web_fetch_requests=usage.web_fetch_requests if usage else 0,
                cost_usd=cost,
            )
        )
