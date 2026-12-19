"""Structured answers agents submit through their submit tool.

Decisions reuse the simulator's ``Decision`` union, so a valid submission is a
valid ``ubs_sim`` decision list.
"""

from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ubs_sim.engine.decisions import Decision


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
        default=None, description="Why this estimate, when there is no source"
    )

    @model_validator(mode="after")
    def _one_basis(self) -> Self:
        if (self.source_url is None) == (self.estimate_rationale is None):
            raise ValueError(
                f"figure {self.name!r}: give exactly one of source_url or estimate_rationale"
            )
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


class ResearchPlanSubmission(Submission):
    tasks: list[ResearchTask] = []


class ResearchResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    findings: str = Field(description="What you found, with the key numbers")
    sources: list[str] = Field(default=[], description="URLs retrieved this round")
    nothing_found_reason: str | None = Field(
        default=None, description="Exactly why nothing usable was found, if so"
    )


class ProposalsSubmission(Submission):
    research: list[ResearchResult] = Field(
        default=[], description="One result per research task assigned to you"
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


class DecisionSubmission(Submission):
    decisions: list[DecisionItem] = []
    rejected: list[RejectedProposal] = []
    disagreements: list[Disagreement] = []
    open_questions: list[str] = []
    notebook_notes: list[str] = Field(default=[], description="Plan points to remember")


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


class DisagreementText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic: str
    text: str = Field(description="Who meant what, who won and why")


class IndexedText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    text: str


class ResearchText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task_id: str
    what: str
    why: str
    result: str


class LogNarrative(Submission):
    """The month log's written parts, in the log language."""

    questions: list[str] = Field(default=[], description="At most 8, most important first")
    ubs_questions: list[str] = Field(default=[], description="Questions only UBS can answer")
    disagreements: list[DisagreementText] = []
    summary: str = ""
    decision_rationales: list[IndexedText] = []
    rejection_reasons: list[IndexedText] = []
    estimate_rationales: list[IndexedText] = []
    research: list[ResearchText] = []


def tool_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for a submit tool's input."""
    schema = model.model_json_schema()
    schema.pop("title", None)
    return schema
