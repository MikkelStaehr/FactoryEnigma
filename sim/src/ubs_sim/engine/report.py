"""RoundReport and run summaries. All models serialise to JSON for agents and the GUI."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ubs_sim.enums import CapexCategory, FlowStage, I45Requirement, OpexCategory


class ReportModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StepReport(ReportModel):
    stage: FlowStage
    equipment: Literal["legacy", "new", "none"]
    lines_running: int
    scheduled_hours: float  # line-hours of scheduled working time
    busy_hours: float
    blocked_hours: float  # finished lot could not be handed on (full buffer)
    starved_hours: float  # no lot available
    down_hours: float  # breakdowns, within scheduled time
    utilization: float  # busy / scheduled
    lots_processed: int
    tons_in: float  # mass of the lots completed in the round, before the step
    tons_out: float  # their mass after the step's mass yield
    raw_t_out: float  # the harvested raw t of the lots through the step
    energy_kwh: float
    kwh_per_t: float | None  # per ton in


class BufferReport(ReportModel):
    id: str  # buffer id, or "implicit:<stage>" for legacy storage / hand-over / raw intake
    designed: bool
    capacity_t: float | None  # None: unlimited
    level_t: float  # at the end of the round
    avg_level_t: float
    max_level_t: float
    lots: int


class SimEvent(ReportModel):
    kind: Literal[
        "breakdown",
        "delivery_delay",
        "install_moved",
        "price_overrun",
        "sickness",
        "no_buffer",
        "waiting_for_utilities",
        "raw_write_off",
        "forced_legacy_removal",
        "end_of_game_write_off",
        "below_germination",
        "raw_unprocessed",
    ]
    at: datetime | None = None
    subject: str
    detail: str


class WriteOffReport(ReportModel):
    """Raw seed lost in a round, and the campaign it belonged to.

    The raw seed was booked as raw material when it was bought, so a loss books only the
    materials the lost lots carry; it shows as fewer units sold (SPEC.md#economics).
    """

    campaign: int | None  # the campaign whose raw seed was lost (None: opening stock)
    # next_campaign / end_of_game: not pelleted in time; sorted_out: good seed a step lost
    # (process loss); below_germination: lots under the sales minimum (SPEC.md#lot-quality)
    kind: Literal["next_campaign", "end_of_game", "sorted_out", "below_germination"]
    lots: int
    raw_t: float  # raw material lost, in harvested-ton equivalents
    eur: float  # booked as a write-off (opex): the materials in the lost lots
    stage: FlowStage | None = None  # below_germination: the step after which they stopped
    materials_eur: float = 0.0  # the materials part of eur (all of it)
    purchase_eur: float = 0.0  # what the lost raw seed was bought for (booked already)


class DecisionOutcome(ReportModel):
    index: int  # position in the round's decision list
    action: str | None
    detail: str  # summary when accepted, reason when rejected


class I45EffectReport(ReportModel):
    """An Industry 4.5 effect applied in the round (SPEC.md#industry-45-effects)."""

    effect: str  # an I45Requirement value, or "rapid_tests" (the laboratory)
    where: list[str]  # steps, or machines for predictive maintenance
    detail: str
    saved_eur: float | None = None  # opex saved this round; None for effects on the flow


class I45Status(ReportModel):
    requirement: I45Requirement
    met: bool
    reason: str


class EconomicsReport(ReportModel):
    opex_eur: float
    opex_by_category: dict[OpexCategory, float]
    capex_eur: float  # posted this round
    capex_by_category: dict[CapexCategory, float]
    depreciation_eur: float
    capex_spent_eur: float  # all rounds so far
    capex_budget_remaining_eur: float  # budget - spent
    committed_capex_eur: float  # spent + unbooked orders + project wages to round 38
    tons_sold: float
    units_sold: float
    cost_per_unit_eur: float | None  # (opex + depreciation) / units sold


class StoppedLots(ReportModel):
    lots: int
    raw_t: float
    eur: float  # what they cost and gave nothing for: their raw seed's purchase + materials


class QualityReport(ReportModel):
    """Lot quality in the round (SPEC.md#lot-quality)."""

    min_sales_germination_pct: float = 0.0
    sold_germination_pct: float | None = None  # tons-weighted, lots sold this round
    stock_germination_pct: float | None = None  # tons-weighted, measured lots in the plant
    stock_waste_share: float | None = None  # tons-weighted, lots in the plant
    # Good seed lost per step this round (process loss), in harvested-ton equivalents
    sorted_out_raw_t: dict[FlowStage, float] = {}
    # Lots stopped this round under the sales minimum, by the step after which they were
    # tested and stopped (where in the flow they were lost)
    stopped: dict[FlowStage, StoppedLots] = {}
    below_minimum_lots: int = 0  # all stopped lots this round
    below_minimum_raw_t: float = 0.0
    # Seed mass into pelleting / the harvested raw t it came from, this round's lots; and
    # the most the raw material allows (SPEC.md#lot-quality)
    yield_to_pelleting: float | None = None
    yield_cap: float = 0.0


class RoundReport(ReportModel):
    round: int
    year: int
    month: int
    campaign: int | None
    seed: int

    raw_arrived_t: float
    raw_waiting_t: float  # raw seed not yet cleaned, at the end of the round
    raw_written_off_t: float  # raw t lost this round (sum of write_offs; not booked again)
    write_offs: list[WriteOffReport]
    campaign_tons_raw: float  # harvested raw t that finished pelleting in the window
    steps: list[StepReport]
    bottleneck: FlowStage | None

    lots_in_hold: int
    hold_tons: float
    buffers: list[BufferReport]
    blocking_hours: float

    energy_kwh: float
    electricity_kwh: float
    heat_kwh: float
    energy_kwh_per_t: float | None  # per raw t finished in pelleting

    economics: EconomicsReport
    quality: QualityReport = Field(default_factory=QualityReport)
    events: list[SimEvent]
    accepted_decisions: list[DecisionOutcome]
    rejected_decisions: list[DecisionOutcome]
    industry45: list[I45Status]
    industry45_met: int
    industry45_effects: list[I45EffectReport] = []
    game_over: bool

    def step(self, stage: FlowStage) -> StepReport:
        return next(s for s in self.steps if s.stage is stage)


class CampaignResult(ReportModel):
    """Score components of one campaign (SPEC.md#scoring)."""

    campaign: int
    tons_raw: float  # raw t finished in pelleting during the campaign window
    raw_written_off_t: float  # this campaign's raw seed lost when the next one arrives
    units_sold: float  # over the campaign year (August to July, or to the end of the game)
    opex_eur: float
    depreciation_eur: float
    cost_per_unit_eur: float | None
    industry45_met: int  # at the last simulated round of the campaign window
    industry45: list[I45Status] = []  # each requirement in that round, met or not, and why
    industry45_round: int | None = None  # that round


class Stat(ReportModel):
    mean: float
    std: float
    min: float
    max: float


class CampaignStats(ReportModel):
    campaign: int
    tons_raw: Stat
    cost_per_unit_eur: Stat | None
    industry45_met: Stat


class MonteCarloSummary(ReportModel):
    runs: int
    seed: int
    rounds: int
    campaigns: list[CampaignStats]
    capex_budget_remaining_eur: Stat
