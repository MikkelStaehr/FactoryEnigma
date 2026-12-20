"""Simulation parameters (SPEC.md#simulation). Every number is a Figure."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from ubs_sim.enums import LINE_STAGES, LOCKED_STAGES, FlowStage
from ubs_sim.figure import (
    Confidence,
    Figure,
    FractionFigure,
    NonNegativeFigure,
    PositiveFigure,
    ShareFigure,
)
from ubs_sim.models.common import SimModel
from ubs_sim.rules import RULES

_SHARE_TOLERANCE = 1e-6
CONFIDENCES: tuple[Confidence, ...] = ("low", "medium", "high")


# Price overruns (SPEC.md#random-events). Defaults, so states saved before these
# parameters existed still load; a scenario may set its own.
def _overrun_probability() -> dict[Confidence, Figure]:
    def share(value: float, confidence: str) -> Figure:
        return Figure(
            value=value,
            estimate=f"TODO: share of prices estimated with {confidence} confidence that "
            "turn out higher when the asset is delivered.",
        )

    return {"low": share(0.5, "low"), "medium": share(0.25, "medium"), "high": share(0.1, "high")}


def _estimate(value: float, why: str) -> Figure:
    return Figure(value=value, estimate=f"TODO (ask UBS): {why}")


# Lot quality (SPEC.md#lot-quality). Defaults, so older states and scenarios load.
def _raw_germination_pct() -> Figure:
    return _estimate(90, "mean germination of raw seed at intake, per batch (Q-018).")


def _raw_germination_sd_pct() -> Figure:
    return _estimate(4, "spread (standard deviation) of raw-seed germination between batches.")


def _raw_waste_share() -> Figure:
    return _estimate(0.08, "mean share of waste (impurities, chaff, dust) in raw seed at intake.")


def _raw_waste_sd() -> Figure:
    return _estimate(0.03, "spread (standard deviation) of the waste share between batches.")


def _min_sales_germination_pct() -> Figure:
    return _estimate(
        80,
        "lowest germination a lot may be sold with; 80 % is the EU minimum for monogerm "
        "sugar beet seed as remembered, not looked up (Q-019).",
    )


def _waste_removal_by_stage() -> dict[FlowStage, Figure]:
    """Share of a lot's waste a step removes when its machines give no figure."""
    return {
        FlowStage.PRE_CLEANING: _estimate(0.5, "share of waste pre-cleaning removes."),
        FlowStage.CLEANING_CALIBRATION: _estimate(1.0, "cleaning removes the rest of the waste."),
    }


def _processing_value() -> dict[FlowStage, Figure]:
    """What a step's processing is worth per raw ton (energy, labour, materials), for the
    write-off of a lot stopped after it."""
    values = {
        FlowStage.PRE_CLEANING: (5, "pre-cleaning"),
        FlowStage.CLEANING_CALIBRATION: (10, "cleaning and calibration"),
        FlowStage.GRINDING: (10, "grinding"),
        FlowStage.OPTICAL_SORTING: (15, "optical sorting"),
        FlowStage.STEEPING: (20, "steeping and drying"),
        FlowStage.PRIMING: (20, "priming and drying"),
        FlowStage.PELLETING: (
            300,
            "pelleting and drying, mostly pelleting material (2 t per raw t)",
        ),
        FlowStage.COATING: (150, "coating, mostly treatment chemicals"),
        FlowStage.PACKING: (40, "packing, mostly packaging"),
        FlowStage.PALLETIZING: (5, "palletizing"),
    }
    return {
        stage: _estimate(value, f"value of {what} per raw ton, EUR (Q-021).")
        for stage, (value, what) in values.items()
    }


def _overrun_max_share() -> Figure:
    return Figure(
        value=0.3,
        estimate="TODO: largest overrun as a share of the estimated price; overruns are "
        "drawn evenly between 0 and this share (the controller's reserve for low "
        "confidence is 30 %).",
    )


def _campaign_months() -> set[int]:
    start = int(RULES.campaign_start_month.value)
    end = int(RULES.campaign_end_month.value)
    length = (end - start) % 12 + 1
    return {(start - 1 + i) % 12 + 1 for i in range(length)}


class ShiftPattern(SimModel):
    """Working time of one shift pattern: hours per day on the first N weekdays."""

    hours_per_day: PositiveFigure
    days_per_week: PositiveFigure

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        if self.hours_per_day.value > 24:
            raise ValueError("hours_per_day must be <= 24")
        if self.days_per_week.value > 7:
            raise ValueError("days_per_week must be <= 7")
        return self


class SimParams(SimModel):
    # Raw material (SPEC.md#raw-material-arrivals)
    raw_supply_t_by_campaign: dict[int, NonNegativeFigure]  # contracted in advance
    opening_stock_raw_t: NonNegativeFigure  # pelleted stock at the start (scenario lots)
    arrival_share_by_month: dict[int, ShareFigure]  # calendar month -> share of supply
    steeping_share: ShareFigure  # share of lots that need steeping
    origin_fr_share: ShareFigure  # rest is IT
    genetic_lines: list[str] = Field(min_length=1)

    # Campaign and shifts (SPEC.md#shifts)
    intake_cutoff_days: NonNegativeFigure  # default; teams override per campaign
    shift_start_hour: NonNegativeFigure  # for patterns shorter than 24 h
    shift_4_crews: ShiftPattern
    shift_3_crews: ShiftPattern
    off_campaign_shift: ShiftPattern
    off_campaign_crews: PositiveFigure

    # Staffing and sickness (SPEC.md#random-events)
    operators_per_line_per_shift: NonNegativeFigure  # default for new lines
    relief_operators_per_step: NonNegativeFigure
    sickness_absence_rate: ShareFigure  # per operator per day

    # Breakdowns and deliveries (SPEC.md#random-events)
    default_mttr_h: PositiveFigure
    default_availability: FractionFigure  # when a spec has no OEE
    delivery_delay_probability: ShareFigure
    delivery_delay_max_months: PositiveFigure
    # Price overruns at delivery, by the confidence of the estimated price
    price_overrun_probability: dict[Confidence, ShareFigure] = Field(
        default_factory=_overrun_probability
    )
    price_overrun_max_share: ShareFigure = Field(default_factory=_overrun_max_share)

    # Economics (SPEC.md#economics)
    electricity_eur_per_kwh: NonNegativeFigure
    heat_eur_per_kwh: NonNegativeFigure
    compressed_air_kwh_per_nm3: NonNegativeFigure
    extraction_kwh_per_1000_m3: NonNegativeFigure
    storage_eur_per_t_month: NonNegativeFigure
    pellet_tkw_g: PositiveFigure  # thousand-kernel weight of the finished pellet
    mass_yield: dict[FlowStage, PositiveFigure]  # output t / input t per process step

    # Lot quality (SPEC.md#lot-quality): each raw batch gets a germination and a waste
    # share at intake, drawn around these means; lots below the minimum are not sold.
    raw_germination_pct: NonNegativeFigure = Field(default_factory=_raw_germination_pct)
    raw_germination_sd_pct: NonNegativeFigure = Field(default_factory=_raw_germination_sd_pct)
    raw_waste_share: ShareFigure = Field(default_factory=_raw_waste_share)
    raw_waste_sd: NonNegativeFigure = Field(default_factory=_raw_waste_sd)
    min_sales_germination_pct: NonNegativeFigure = Field(default_factory=_min_sales_germination_pct)
    waste_removal_by_stage: dict[FlowStage, ShareFigure] = Field(
        default_factory=_waste_removal_by_stage
    )
    # EUR per raw ton a step's processing adds to a lot: a lot stopped below the sales
    # minimum is written off at the raw value plus the processing it has had.
    processing_value_eur_per_raw_t: dict[FlowStage, NonNegativeFigure] = Field(
        default_factory=_processing_value
    )

    # Legacy black box (SPEC.md#legacy-equipment)
    legacy_energy_kwh_per_t: NonNegativeFigure  # per raw t through the whole plant
    legacy_maintenance_eur_per_t: NonNegativeFigure  # per raw t through the whole plant

    @model_validator(mode="after")
    def _check_params(self) -> Self:
        months = set(self.arrival_share_by_month)
        outside = sorted(months - _campaign_months())
        if outside:
            raise ValueError(f"arrival months must lie in the campaign window, got {outside}")
        campaigns = set(range(1, int(RULES.campaigns.value) + 1))
        if set(self.raw_supply_t_by_campaign) != campaigns:
            raise ValueError(f"raw_supply_t_by_campaign must cover campaigns {sorted(campaigns)}")
        total = sum(f.value for f in self.arrival_share_by_month.values())
        supply = sum(f.value for f in self.raw_supply_t_by_campaign.values())
        if supply > 0 and abs(total - 1) > _SHARE_TOLERANCE:
            raise ValueError(f"arrival shares must sum to 1, got {total:g}")
        missing = sorted(s.value for s in LOCKED_STAGES - set(self.mass_yield))
        if missing:
            raise ValueError(f"mass_yield must cover every locked process step; missing {missing}")
        extra = sorted(s.value for s in set(self.mass_yield) - LINE_STAGES)
        if extra:
            raise ValueError(f"mass_yield is for process steps; not {extra}")
        if self.shift_start_hour.value >= 24:
            raise ValueError("shift_start_hour must be < 24")
        missing_conf = [c for c in CONFIDENCES if c not in self.price_overrun_probability]
        if missing_conf:
            raise ValueError(f"price_overrun_probability needs a share for {missing_conf}")
        return self

    def stage_yield(self, stage: FlowStage) -> float:
        """A step's mass yield when its machines give none (an added step: 1)."""
        figure = self.mass_yield.get(stage)
        if figure is not None:
            return figure.value
        return 1.0

    def processing_value(self, stage: FlowStage) -> float:
        figure = self.processing_value_eur_per_raw_t.get(stage)
        return figure.value if figure is not None else 0.0

    def stage_waste_removal(self, stage: FlowStage) -> float:
        figure = self.waste_removal_by_stage.get(stage)
        return figure.value if figure is not None else 0.0

    @property
    def units_per_t(self) -> float:
        """Units (100,000 seeds) per ton of finished pellets."""
        return 1e6 / self.pellet_tkw_g.value * 1000 / 100_000
