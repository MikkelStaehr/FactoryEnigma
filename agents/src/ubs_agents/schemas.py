"""Structured answers agents submit through their submit tool.

Decisions reuse the simulator's ``Decision`` union, so a valid submission is a
valid ``ubs_sim`` decision list.
"""

from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ubs_sim.engine.decisions import Decision
from ubs_sim.figure import Confidence


class Submission(BaseModel):
    model_config = ConfigDict(extra="ignore")


class FigureClaim(BaseModel):
    """A number an agent relies on: a source URL it retrieved, or an estimate."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(description="What the number is, e.g. 'cleaner capacity (t/h)'")
    value: float
    unit: str | None = None
    source_url: str | None = Field(
        default=None, description="URL retrieved with web_search/web_fetch, or SPEC.md#anchor"
    )
    estimate_rationale: str | None = Field(
        default=None,
        description="When there is no source: the basis (comparable plants, order of "
        "magnitude) and what you searched for without finding it",
    )
    interval: list[float] | None = Field(
        default=None, description="Estimates only: [low, high] the real value lies in"
    )
    confidence: Confidence | None = Field(
        default=None, description="Estimates only: how sure you are (low, medium, high)"
    )

    @model_validator(mode="after")
    def _one_basis(self) -> Self:
        if (self.source_url is None) == (self.estimate_rationale is None):
            raise ValueError(
                f"figure {self.name!r}: give exactly one of source_url or estimate_rationale"
            )
        if self.estimate_rationale is None:
            if self.interval is not None or self.confidence is not None:
                raise ValueError(
                    f"figure {self.name!r}: interval and confidence belong to estimates"
                )
            return self
        if self.confidence is None or self.interval is None:
            raise ValueError(
                f"figure {self.name!r}: an estimate needs an interval [low, high] and a "
                "confidence (low, medium or high)"
            )
        if len(self.interval) != 2 or not self.interval[0] <= self.value <= self.interval[1]:
            raise ValueError(f"figure {self.name!r}: interval must be [low, high] around the value")
        return self


class Proposal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(description="Short id unique within your submission, e.g. 'P1'")
    title: str
    decisions: list[Decision] = Field(description="Decisions in the order they must be applied")
    rationale: str
    figures: list[FigureClaim] = []
    est_cost_eur: float | None = Field(
        default=None, description="Capex this proposal commits, in EUR (0 if none)"
    )


class ResearchTask(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(description="Short id, e.g. 'R1'")
    agent: str = Field(description="Staff id of the member who researches it")
    what: str = Field(description="Exactly what to find out")
    why: str = Field(description="Which decision it unblocks")
    equipment: bool = Field(
        default=False,
        description="true if the task asks for data on machines or units (capacity, power, "
        "dimensions)",
    )
    for_order: str | None = Field(
        default=None,
        description="The id of an ordered machine or utility unit this task is needed for "
        "(e.g. 'M-PEL-1'); null if none",
    )


class ResearchPlanSubmission(Submission):
    tasks: list[ResearchTask] = Field(
        default=[],
        description="Most important first: members research in this order, and when the "
        "round's budget runs short the last tasks are cut",
    )


class ResearchResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    status: Literal["found", "partial", "nothing_found"] = Field(
        description="found: the task is done (an equipment task: capacity, kW and dimensions "
        "from a fetched datasheet or product page); partial: something is still missing; "
        "nothing_found: none of it"
    )
    findings: str = Field(description="What you found, with the key numbers")
    queries: list[str] = Field(
        default=[], description="The web_search queries you ran for this task, exactly as run"
    )
    sources: list[str] = Field(
        default=[],
        description="URLs you used: retrieved in this run, or listed in the research catalog",
    )
    datasheets: list[str] = Field(
        default=[],
        description="Equipment task: the datasheets or product pages you fetched with "
        "web_fetch that the capacity, kW and dimensions come from",
    )
    nothing_found_reason: str | None = Field(
        default=None,
        description="For partial or nothing_found: exactly what was not found, and why",
    )


class Refetch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str
    missing: str = Field(description="What was missing in the catalog's extract of this page")


class ProposalsSubmission(Submission):
    research: list[ResearchResult] = Field(
        default=[], description="One result per research task assigned to you"
    )
    refetched: list[Refetch] = Field(
        default=[],
        description="Every research catalog page you fetched again, with what its extract "
        "was missing",
    )
    proposals: list[Proposal] = []
    questions: list[str] = Field(default=[], description="Questions you could not answer")
    concerns: list[str] = []


class Challenge(BaseModel):
    model_config = ConfigDict(extra="ignore")

    to_agent: str = Field(description="Staff id of the agent you challenge")
    proposal_ref: str = Field(description="Proposal reference, e.g. 'S-PE/P1'")
    question: str


class DiscussionSubmission(Submission):
    challenges: list[Challenge] = []
    done: bool = Field(default=False, description="True when no further discussion is needed")


class Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proposal_ref: str
    stance: Literal["support", "object", "amend"]
    argument: str


class RepliesSubmission(Submission):
    replies: list[Reply] = []


class Position(BaseModel):
    model_config = ConfigDict(extra="ignore")

    agent: str
    position: str


class Disagreement(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic: str
    positions: list[Position]
    outcome: str
    winner: str | None = Field(default=None, description="Staff id whose view won, if any")
    why: str


class DecisionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decision: Decision
    proposed_by: list[str] = Field(description="Proposal refs or staff ids behind it")
    rationale: str


class RejectedProposal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proposal_ref: str
    reason: str


class UbsQuestionDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question: str = Field(description="A question only UBS (the plant's owner) can answer")
    estimate: str = Field(
        description="What the team works with until UBS answers: the value or assumption "
        "and its basis"
    )


class NotebookClosure(BaseModel):
    model_config = ConfigDict(extra="ignore")

    item: str = Field(
        description="The notebook item's number in the briefing, e.g. 'P3', 'O2' or 'F4'"
    )
    reason: str = Field(description="Done, answered (with the answer), out of date, or merged")


class DecisionSubmission(Submission):
    decisions: list[DecisionItem] = []
    rejected: list[RejectedProposal] = []
    disagreements: list[Disagreement] = []
    open_questions: list[str] = []
    ubs_questions: list[UbsQuestionDraft] = Field(
        default=[], description="New questions for UBS, each with the team's working estimate"
    )
    notebook_notes: list[str] = Field(default=[], description="Plan points to remember")
    close_plan: list[NotebookClosure] = Field(
        default=[], description="Notebook plan items (P1, P2, ...) that are done or out of date"
    )
    close_questions: list[NotebookClosure] = Field(
        default=[],
        description="Notebook open questions (O1, O2, ...) that are answered or no longer relevant",
    )
    add_facts: list[str] = Field(
        default=[],
        description="Known facts the team has established, to hold from now on: one sentence "
        "each, with its basis (e.g. what research showed does not exist)",
    )
    close_facts: list[NotebookClosure] = Field(
        default=[], description="Known facts (F1, F2, ...) that no longer hold"
    )


class ReviewItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int = Field(description="Index of the decision under review")
    approve: bool
    reason: str


class ReviewSubmission(Submission):
    items: list[ReviewItem] = []


class TriageSubmission(Submission):
    mode: Literal["full", "light"]
    reason: str


class TextSubmission(Submission):
    text: str


class Notebook(Submission):
    """The team's shared memory across rounds (kept in English)."""

    plan: list[str] = []
    open_questions: list[str] = []
    assumptions: list[str] = []
    decisions: list[str] = Field(default=[], description="Earlier decisions, newest last")
    # Known facts: kept by the code (the project manager adds and closes them in the
    # decision; the agent config's known_facts are always kept), not by the summarizer.
    facts: list[str] = []


class DisagreementText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic: str
    text: str = Field(description="Who meant what, who won and why")


class IndexedText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    text: str


class SteeringText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    project_manager: str = Field(description="The project manager's reason, translated")
    controller: str = Field(description="The controller's reason, translated")


class ResearchText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    what: str
    why: str
    result: str


class UbsQuestionText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int = Field(description="Index of the question in the material's ubs_questions")
    question: str
    estimate: str
    affects: list[str] = Field(
        default=[], description="Paths of the model values the answer would change"
    )


class LogNarrative(Submission):
    """The month log's written parts, in the log language."""

    questions: list[str] = Field(default=[], description="At most 8, most important first")
    ubs_questions: list[UbsQuestionText] = Field(
        default=[], description="The team's new questions for UBS, translated"
    )
    disagreements: list[DisagreementText] = []
    summary: str = ""
    decision_rationales: list[IndexedText] = []
    rejection_reasons: list[IndexedText] = []
    estimate_rationales: list[IndexedText] = []
    research: list[ResearchText] = []
    steering: list[SteeringText] = []


class AnswerChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str = Field(description="Path of the model value, from the list of values")
    value: float = Field(description="The new value, in the unit of the current value")
    quote: str = Field(description="The words of UBS's answer that give this value, verbatim")


class AnswerPlanItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question_id: str
    changes: list[AnswerChange] = []
    note: str = Field(default="", description="Why nothing (or not more) changes, if so")


class AnswerPlanSubmission(Submission):
    items: list[AnswerPlanItem] = []


def tool_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for a submit tool's input."""
    schema = model.model_json_schema()
    schema.pop("title", None)
    return schema
