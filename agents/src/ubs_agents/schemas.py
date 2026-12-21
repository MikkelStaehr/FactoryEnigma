"""Structured answers agents submit through their submit tool.

Decisions reuse the simulator's ``Decision`` union, so a valid submission is a
valid ``ubs_sim`` decision list.
"""

from __future__ import annotations

from typing import Any, Literal, Self, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ubs_sim.engine.decisions import Decision
from ubs_sim.figure import Confidence

# The process steps and other areas of the plant (research tasks, the research catalog).
CatalogStage = Literal[
    "pre_cleaning",
    "cleaning_calibration",
    "grinding",
    "optical_sorting",
    "steeping",
    "priming",
    "pelleting",
    "coating",
    "packing",
    "palletizing",
    "utilities",
    "lab",
    "sampling",
    "storage",
    "building",
    "automation",
    "other",
]


class Submission(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _lists_from_text(cls, data: Any) -> Any:
        """A list field sent as one text becomes a list of it (a model slip that is not
        worth a retry)."""
        if not isinstance(data, dict):
            return data
        fixed = dict(data)
        for name, info in cls.model_fields.items():
            value = fixed.get(name)
            if isinstance(value, str) and get_origin(info.annotation) is list:
                fixed[name] = [value] if value.strip() else []
        return fixed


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
        if self.estimate_rationale is None:  # a sourced number: no interval or confidence
            self.interval = None
            self.confidence = None
            return self
        if self.confidence is None:
            raise ValueError(
                f"figure {self.name!r}: an estimate needs a confidence (low, medium or high)"
            )
        # The interval of a number in `figures` is optional; one that does not hold the
        # value is left out rather than sent back (decisions still need theirs).
        if self.interval is not None and (
            len(self.interval) != 2 or not self.interval[0] <= self.value <= self.interval[1]
        ):
            self.interval = None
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
    stage: CatalogStage | None = Field(
        default=None, description="The process step or area the task is about, if one"
    )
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


REF_RULE = (
    "Proposal reference exactly as listed, e.g. 'S-OT/P2', with nothing after it "
    "(element ids and notes belong in the text)"
)


class Challenge(BaseModel):
    model_config = ConfigDict(extra="ignore")

    to_agent: str = Field(description="Staff id of the agent you challenge")
    proposal_ref: str = Field(description=REF_RULE)
    question: str


class DiscussionSubmission(Submission):
    challenges: list[Challenge] = []
    done: bool = Field(default=False, description="True when no further discussion is needed")


class Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proposal_ref: str = Field(description=REF_RULE)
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


class Alternative(BaseModel):
    model_config = ConfigDict(extra="ignore")

    option: str = Field(description="An option the team did not take")
    why_not: str = Field(description="Why not, in one line")


class KeyAssumption(BaseModel):
    model_config = ConfigDict(extra="ignore")

    assumption: str = Field(
        description="The number or assumption the decision rests on most, with its value"
    )
    would_change_if: str = Field(
        description="What would have to change for the team to decide otherwise"
    )


class DecisionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decision: Decision
    proposed_by: list[str] = Field(
        description="Proposal refs or staff ids behind it, each exactly as listed "
        "('S-OT/P2', 'S-PM'), with nothing after it"
    )
    rationale: str
    # Defaults: answers saved before these fields still parse, and a missing one is noted
    # in the round's notes rather than retried.
    alternatives: list[Alternative] = Field(
        default=[],
        description="The options not taken (doing nothing or waiting counts), each with why "
        "not in one line; for a free, reversible step one alternative is enough",
    )
    key_assumption: KeyAssumption | None = Field(
        default=None,
        description="The number or assumption this decision rests on most, and what would "
        "have to change to decide otherwise",
    )


class RejectedProposal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proposal_ref: str = Field(description=REF_RULE)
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


class LastRoundReview(BaseModel):
    """A look back at last round's decisions: four points, one short sentence each."""

    model_config = ConfigDict(extra="ignore")

    expected: str = Field(description="What we expected from last round's decisions")
    happened: str = Field(description="What happened (last month's report)")
    assumptions: str = Field(
        description="Which key assumptions of last round's decisions were confirmed or "
        "refuted, and by what"
    )
    adjust: str = Field(description="What we adjust because of it")


class DecisionSubmission(Submission):
    last_round_review: LastRoundReview | None = Field(
        default=None,
        description="From round 2: a look back at last round's decisions, four short points",
    )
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


class RetroSubmission(Submission):
    """The project manager's look back at a campaign (at most 10 points in all)."""

    went_well: list[str] = Field(default=[], description="What went well, one line each")
    do_differently: list[str] = Field(
        default=[], description="What the team would do differently, one line each"
    )
    learned: list[str] = Field(
        default=[], description="What the team learned about the plant, one line each"
    )


class Notebook(Submission):
    """The team's shared memory across rounds (kept in English)."""

    plan: list[str] = []
    open_questions: list[str] = []
    assumptions: list[str] = []
    decisions: list[str] = Field(default=[], description="Earlier decisions, newest last")
    # Known facts: kept by the code (the project manager adds and closes them in the
    # decision; the agent config's known_facts are always kept), not by the summarizer.
    facts: list[str] = []
    # Lessons from the campaign retros ("learned" and "do differently"): kept by the
    # code, at most notebook_max_lessons; the summarizer only compresses the older ones
    # when a retro adds new ones past the cap.
    lessons: list[str] = []


class PositionText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    agent: str
    text: str = Field(description="The party's argument, translated, in one line")


class DisagreementText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int | None = Field(
        default=None,
        description="Index in the material's disagreements; null for one found only in "
        "the discussion",
    )
    topic: str
    positions: list[PositionText] = []
    outcome: str = ""
    winner: str | None = None
    why: str = ""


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


class AlternativeText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    option: str
    why_not: str


class ChoiceText(BaseModel):
    """A decision's alternatives and key assumption, translated (keeps the index)."""

    model_config = ConfigDict(extra="ignore")

    index: int
    alternatives: list[AlternativeText] = []
    key_assumption: KeyAssumption | None = None


class RetroText(BaseModel):
    model_config = ConfigDict(extra="ignore")

    went_well: list[str] = []
    do_differently: list[str] = []
    learned: list[str] = []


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
    controller_reasons: list[IndexedText] = Field(
        default=[], description="The controller's assessment of a decision, translated"
    )
    decision_choices: list[ChoiceText] = []
    last_round_review: LastRoundReview | None = None
    retro: RetroText | None = None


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
