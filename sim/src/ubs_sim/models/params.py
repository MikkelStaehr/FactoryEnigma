"""Simulation parameters (SPEC.md#simulation). Every number is a Figure."""

from __future__ import annotations

import math
import random
from typing import Any, Self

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


def _materials_value() -> dict[FlowStage, Figure]:
    """Materials a step puts into a lot, EUR per ton of mass into the step: opex when the
    lot is sold or stopped."""
    values = {
        FlowStage.PELLETING: (327, "pelleting material per t of seed pelleted"),
        FlowStage.COATING: (61, "seed treatment (coating chemicals) per t of pellets"),
        FlowStage.PACKING: (15, "packaging per t of pellets"),
    }
    return {
        stage: _estimate(
            value,
            f"{what}, EUR; from the earlier 250/140/35 EUR per raw t with the old yields, "
            "so a unit still carries about 0.74 EUR (Q-021).",
        )
        for stage, (value, what) in values.items()
    }


# Yield (SPEC.md#lot-quality). Defaults, so older states load.
def _inherent_yield() -> dict[FlowStage, Figure]:
    """Share of the mass a step keeps at best, set by the raw material, not the
    equipment. Their product is the yield cap."""
    return {
        FlowStage.CLEANING_CALIBRATION: _estimate(
            0.49,
            "share of the harvested mass that cleaning and calibration keep at best: sticks, "
            "stones, dirt, foreign seed, multigerm and off-size seed go (Q-023, Q-024).",
        ),
        FlowStage.GRINDING: _estimate(
            0.55, "share of the mass grinding keeps at best: the husk goes (Q-023, Q-024)."
        ),
    }


def _legacy_seed_loss() -> dict[FlowStage, Figure]:
    """Share of the good seed today's plant loses per step (process loss)."""
    return {
        FlowStage.CLEANING_CALIBRATION: _estimate(
            0.18,
            "good seed today's cleaning and calibration lose to imprecise sorting. With "
            "grinding's 10 % and the 27 % cap, today's plant gets 20 % of the harvested raw "
            "material to pelleting (UBS, mundtligt, ubekræftet, 2026-12-20; Q-023, Q-024).",
        ),
        FlowStage.GRINDING: _estimate(0.10, "good seed today's grinding breaks (Q-023, Q-024)."),
    }


def _seed_loss() -> dict[FlowStage, Figure]:
    """Share of the good seed a new line loses per step when its machines give none."""
    return {
        FlowStage.CLEANING_CALIBRATION: _estimate(
            0.05, "good seed a modern cleaning and calibration line loses (Q-023)."
        ),
        FlowStage.GRINDING: _estimate(0.03, "good seed a modern grinder breaks (Q-023)."),
    }


# Raw material purchases (SPEC.md#raw-material-purchases). Defaults, so older states load.
def _raw_purchase() -> Figure:
    return _estimate(
        3000,
        "mean purchase price of a harvested ton of raw seed, EUR (Q-022). If 1,000,000 "
        "DKK/t is the sales value of a ton of usable seed, a harvested ton gives about "
        "26,700 EUR of seed at today's 20 % yield: 3,000 EUR is 11 % of that, and about "
        "6,000 EUR per ha to a grower who harvests 2 t per ha.",
    )


def _raw_purchase_sd() -> Figure:
    return _estimate(
        0.2,
        "spread (standard deviation) of the purchase price between genetic lines, as a "
        "share of the mean: the price follows the parent line's seed yield per ha, which "
        "differs by roughly a fifth between lines (Q-022).",
    )


def drawn_raw_prices(lines: list[str], mean: float, sd_share: float) -> dict[str, float]:
    """Genetic lines' purchase prices per harvested ton, drawn once around the mean.

    Each line's factor is drawn from a normal distribution (1, ``sd_share``), fixed per
    line so a scenario gives every run the same prices, and cut at 0.5 and 1.5. The
    factors are then scaled so the lines average ``mean``, and prices rounded to 10 EUR.
    """
    factors = {
        line: min(1.5, max(0.5, random.Random(f"raw-price:{line}").gauss(1.0, sd_share)))
        for line in lines
    }
    scale = len(factors) / sum(factors.values()) if factors else 1.0
    return {line: round(mean * f * scale, -1) for line, f in factors.items()}


def _overrun_max_share() -> Figure:
    return Figure(
        value=0.3,
        estimate="TODO: largest overrun as a share of the estimated price; overruns are "
        "drawn evenly between 0 and this share (the controller's reserve for low "
        "confidence is 30 %).",
    )


# Breakdowns (SPEC.md#random-events): MTBF in running hours per machine when a spec gives
# none. A default, so states saved before it existed still load.
_MTBF_H: dict[FlowStage, tuple[float, tuple[float, float], str]] = {
    FlowStage.PRE_CLEANING: (400, (150, 1000), "few moving parts: screen drive, fan"),
    FlowStage.CLEANING_CALIBRATION: (
        400,
        (150, 1000),
        "few moving parts (screen drive, fan, deck): an unplanned stop about every two to "
        "three weeks of 24/7 campaign",
    ),
    FlowStage.OPTICAL_SORTING: (300, (100, 800), "ejectors, cameras and air supply"),
    FlowStage.GRINDING: (250, (100, 600), "wear parts: abrasive elements, brushes, belts"),
    FlowStage.STEEPING: (500, (200, 1000), "tanks, pumps and valves"),
    FlowStage.PRIMING: (500, (200, 1000), "tanks or drums, pumps and valves"),
    FlowStage.PELLETING: (
        250,
        (100, 500),
        "many units in series: pans, dosing, dryer, conveyors",
    ),
    FlowStage.COATING: (300, (150, 800), "batch rotor and dosing pumps"),
    FlowStage.PACKING: (
        150,
        (50, 400),
        "weigher, counter and bagger; short jams are a performance loss, not breakdowns",
    ),
    FlowStage.PALLETIZING: (1000, (500, 3000), "robot cell with conveyors"),
}


def _default_mtbf() -> dict[FlowStage, Figure]:
    return {
        stage: Figure(
            value=value,
            estimate=f"TODO (ask UBS, Q-034): running hours between unplanned stops of one "
            f"machine; {why}.",
            confidence="low",
            interval=interval,
        )
        for stage, (value, interval, why) in _MTBF_H.items()
    }


def _effect(value: float, low: float, high: float, why: str) -> Figure:
    return Figure(
        value=value,
        estimate=f"TODO (confirm with UBS and suppliers): {why}",
        confidence="low",
        interval=[low, high],
    )


class I45Effects(SimModel):
    """What Industry 4.5 does to the running plant, where its requirement is covered
    (SPEC.md#industry-45-effects). All estimates; a default, so older states load."""

    no_manual_entry_staff_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.03,
            0.01,
            0.06,
            "share of a step's operator cost saved when nothing is registered by hand "
            "(lot labels, weights, batch records).",
        )
    )
    lot_traceability_staff_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.01,
            0.0,
            0.03,
            "share of a step's operator cost saved when lots and their papers need no searching.",
        )
    )
    inline_quality_loss_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.10,
            0.0,
            0.20,
            "share of a step's process loss saved when the line is tuned on inline "
            "measurements of size, purity and moisture (Q-023, Q-024). The most uncertain "
            "and the most valuable effect.",
        )
    )
    predictive_mtbf_factor: PositiveFigure = Field(
        default_factory=lambda: _effect(
            1.5,
            1.2,
            2.0,
            "MTBF of a machine under condition monitoring and a predictive model, relative "
            "to without: failures are caught and fixed as planned stops.",
        )
    )
    predictive_mttr_factor: PositiveFigure = Field(
        default_factory=lambda: _effect(
            0.75,
            0.5,
            1.0,
            "MTTR of a monitored machine, relative to without: the fault and the parts are "
            "known before the stop.",
        )
    )
    predictive_maintenance_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.10,
            0.0,
            0.25,
            "share of a monitored machine's maintenance cost saved: parts are changed when "
            "worn, not by the calendar.",
        )
    )
    erp_changeover_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.25,
            0.10,
            0.40,
            "share of the changeover and cleanout time between lots saved when orders, "
            "recipes and settings reach the line from ERP.",
        )
    )
    energy_cut: ShareFigure = Field(
        default_factory=lambda: _effect(
            0.03,
            0.01,
            0.06,
            "share of a step's energy saved when it is metered per step and managed.",
        )
    )
    rapid_test_hold_cut_days: NonNegativeFigure = Field(
        default_factory=lambda: _effect(
            2,
            0,
            4,
            "days a germination hold is shortened when the laboratory screens the step's "
            "samples fast (X-ray: empty and damaged seed; multispectral imaging: viability), "
            "so a lot that screens clean is released before the 14-day test ends.",
        )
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
    default_availability: FractionFigure  # whole availability when a spec has no OEE
    default_mtbf_h_by_stage: dict[FlowStage, PositiveFigure] = Field(default_factory=_default_mtbf)
    industry45_effects: I45Effects = Field(default_factory=I45Effects)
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
    # Output t / input t of the process steps without an inherent yield (below)
    mass_yield: dict[FlowStage, PositiveFigure]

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
    # Yield (SPEC.md#lot-quality). The raw material sets the most a step can keep
    # (inherent yield; their product is the yield cap). On top, each step loses a share
    # of the good seed (process loss): today's plant more, new lines less. A machine's
    # seed_reject_share replaces the new lines' default.
    inherent_yield_by_stage: dict[FlowStage, ShareFigure] = Field(default_factory=_inherent_yield)
    legacy_seed_loss_by_stage: dict[FlowStage, ShareFigure] = Field(
        default_factory=_legacy_seed_loss
    )
    seed_loss_by_stage: dict[FlowStage, ShareFigure] = Field(default_factory=_seed_loss)
    # EUR per ton of mass into the step of the materials it puts into a lot (pelleting
    # material, seed treatment, packaging). The lot carries them until it leaves the
    # plant, then they are booked once: as materials when it is sold, as a write-off
    # when it is stopped. Energy, staff and maintenance are opex when they happen.
    materials_eur_per_t: dict[FlowStage, NonNegativeFigure] = Field(
        default_factory=_materials_value
    )

    # Raw material purchases (SPEC.md#raw-material-purchases): the price of a harvested
    # ton per genetic line. A line without a price gets one drawn around the mean.
    raw_purchase_eur_per_t: NonNegativeFigure = Field(default_factory=_raw_purchase)
    raw_purchase_sd_share: NonNegativeFigure = Field(default_factory=_raw_purchase_sd)
    raw_purchase_eur_per_t_by_line: dict[str, NonNegativeFigure] = Field(default_factory=dict)

    # Legacy black box (SPEC.md#legacy-equipment)
    legacy_energy_kwh_per_t: NonNegativeFigure  # per harvested raw t through the whole plant
    legacy_maintenance_eur_per_t: NonNegativeFigure  # per harvested raw t, whole plant

    @model_validator(mode="before")
    @classmethod
    def _migrate(cls, data: Any) -> Any:
        """States saved before the yield model: materials were per raw ton, and cleaning
        and grinding had a plain mass yield. Both are replaced by the defaults."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        data.pop("materials_eur_per_raw_t", None)
        if "inherent_yield_by_stage" not in data and isinstance(data.get("mass_yield"), dict):
            inherent = {str(stage) for stage in _inherent_yield()}
            data["mass_yield"] = {
                k: v for k, v in data["mass_yield"].items() if str(k) not in inherent
            }
        return data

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
        inherent = set(self.inherent_yield_by_stage)
        missing = sorted(s.value for s in LOCKED_STAGES - set(self.mass_yield) - inherent)
        if missing:
            raise ValueError(
                "mass_yield and inherent_yield_by_stage must cover every locked process "
                f"step; missing {missing}"
            )
        both = sorted(s.value for s in set(self.mass_yield) & inherent)
        if both:
            raise ValueError(f"a step has a mass_yield or an inherent yield, not both: {both}")
        for name, stages in (
            ("mass_yield", set(self.mass_yield)),
            ("inherent_yield_by_stage", inherent),
            ("legacy_seed_loss_by_stage", set(self.legacy_seed_loss_by_stage)),
            ("seed_loss_by_stage", set(self.seed_loss_by_stage)),
        ):
            extra = sorted(s.value for s in stages - LINE_STAGES)
            if extra:
                raise ValueError(f"{name} is for process steps; not {extra}")
        if self.shift_start_hour.value >= 24:
            raise ValueError("shift_start_hour must be < 24")
        missing_conf = [c for c in CONFIDENCES if c not in self.price_overrun_probability]
        if missing_conf:
            raise ValueError(f"price_overrun_probability needs a share for {missing_conf}")
        mean, sd = self.raw_purchase_eur_per_t.value, self.raw_purchase_sd_share.value
        missing_lines = [
            g for g in self.genetic_lines if g not in self.raw_purchase_eur_per_t_by_line
        ]
        for line, price in drawn_raw_prices(missing_lines, mean, sd).items():
            self.raw_purchase_eur_per_t_by_line[line] = Figure(
                value=price,
                estimate=f"TODO (ask UBS, Q-022): purchase price of {line} per harvested t, "
                f"EUR, drawn at scenario start around {mean:,.0f} with sd {sd:.0%}.",
            )
        return self

    def stage_yield(self, stage: FlowStage) -> float:
        """A step's mass yield when its machines give none (an added step: 1). For a
        step with an inherent yield, see line_yield."""
        figure = self.mass_yield.get(stage)
        if figure is not None:
            return figure.value
        return 1.0

    def inherent_yield(self, stage: FlowStage) -> float | None:
        figure = self.inherent_yield_by_stage.get(stage)
        return figure.value if figure is not None else None

    def seed_loss(self, stage: FlowStage, legacy: bool) -> float:
        """Default process loss: the share of the good seed a step loses."""
        losses = self.legacy_seed_loss_by_stage if legacy else self.seed_loss_by_stage
        figure = losses.get(stage)
        return figure.value if figure is not None else 0.0

    def line_yield(self, stage: FlowStage, loss: float) -> float:
        """Mass yield of a line that loses ``loss`` of the good seed: the inherent yield
        times what it keeps, or the step's mass yield where the raw material sets none."""
        inherent = self.inherent_yield(stage)
        return inherent * (1 - loss) if inherent is not None else self.stage_yield(stage)

    @property
    def yield_cap(self) -> float:
        """The most of a harvested ton's mass that can reach pelleting."""
        return math.prod(f.value for f in self.inherent_yield_by_stage.values())

    def yield_to_pelleting(self, legacy: bool) -> float:
        """Share of a harvested ton's mass that reaches pelleting with the default losses."""
        return math.prod(
            f.value * (1 - self.seed_loss(stage, legacy))
            for stage, f in self.inherent_yield_by_stage.items()
        )

    def raw_price(self, line: str) -> float:
        """Purchase price of a harvested ton of the genetic line, EUR."""
        figure = self.raw_purchase_eur_per_t_by_line.get(line)
        return figure.value if figure is not None else self.raw_purchase_eur_per_t.value

    def default_mtbf(self, stage: FlowStage) -> float:
        """Running hours between unplanned stops of a machine whose spec gives none."""
        figure = self.default_mtbf_h_by_stage.get(stage)
        return figure.value if figure is not None else _MTBF_H[stage][0]

    def materials_value(self, stage: FlowStage) -> float:
        """EUR per ton of mass into the step."""
        figure = self.materials_eur_per_t.get(stage)
        return figure.value if figure is not None else 0.0

    def stage_waste_removal(self, stage: FlowStage) -> float:
        figure = self.waste_removal_by_stage.get(stage)
        return figure.value if figure is not None else 0.0

    @property
    def units_per_t(self) -> float:
        """Units (100,000 seeds) per ton of finished pellets."""
        return 1e6 / self.pellet_tkw_g.value * 1000 / 100_000
