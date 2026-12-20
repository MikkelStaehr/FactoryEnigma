"""Yield (inherent loss and process loss) and raw material purchases per genetic line
(SPEC.md#lot-quality, SPEC.md#raw-material-purchases, SPEC.md#economics)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import campaign_results, run, simulate_round
from ubs_sim.enums import FlowStage, LotStatus, OpexCategory
from ubs_sim.models.params import drawn_raw_prices

from .conftest import tagged

CLEANING, GRINDING = FlowStage.CLEANING_CALIBRATION, FlowStage.GRINDING


def _one_raw_lot(greenfield_data: dict[str, Any], tons: float = 20.0) -> FactoryState:
    """August of year 1 with no contracted seed and one raw lot of GL-01 waiting."""
    data = copy.deepcopy(greenfield_data)
    data["current_round"] = 8
    data["sim_params"]["raw_supply_t_by_campaign"] = {c: tagged(0) for c in (1, 2, 3)}
    data["lots"] = [
        {
            "id": "LOT-A",
            "tons": tons,
            "raw_t": tons,
            "genetic_line": "GL-01",
            "origin": "FR",
            "status": "queued",
            "stage": "raw_receipt",
            "needs_steeping": False,
            "campaign": 1,
        }
    ]
    return FactoryState.model_validate(data)


def test_process_loss_is_lost_seed_and_inherent_loss_is_not(greenfield_data) -> None:
    """Today's plant: cleaning keeps 49 % of the mass at best and loses 18 % of the good
    seed; grinding keeps 55 % and loses 10 %. Only the good seed lost counts as lost raw
    material, and nothing of it is booked again: it was bought."""
    state = _one_raw_lot(greenfield_data)
    new_state, report = simulate_round(state, seed=1)
    lot = next(x for x in new_state.lots if x.id == "LOT-A")
    assert lot.stage.order >= GRINDING.order, "the lot should be ground within August"
    assert lot.intake_raw_t == 20.0
    assert lot.raw_t == pytest.approx(20 * 0.82 * 0.90)
    cleaning, grinding = report.step(CLEANING), report.step(GRINDING)
    assert cleaning.tons_out == pytest.approx(20 * 0.49 * 0.82)
    assert grinding.tons_out == pytest.approx(cleaning.tons_out * 0.55 * 0.90)
    assert cleaning.raw_t_out == grinding.raw_t_out == 20.0  # harvested t through the step
    lost = report.quality.sorted_out_raw_t
    assert lost[CLEANING] == pytest.approx(20 * 0.18)
    assert lost[GRINDING] == pytest.approx(20 * 0.82 * 0.10)
    # Bought at GL-01's price when it entered cleaning; the loss books nothing more.
    price = new_state.sim_params.raw_price("GL-01")
    opex = report.economics.opex_by_category
    assert lot.purchase_eur == pytest.approx(20 * price)
    assert opex[OpexCategory.RAW_MATERIAL] == pytest.approx(20 * price)
    assert opex[OpexCategory.WRITE_OFF] == 0
    [w] = report.write_offs
    assert w.kind == "sorted_out" and w.eur == 0
    assert w.purchase_eur == pytest.approx((lost[CLEANING] + lost[GRINDING]) * price)


@pytest.mark.parametrize(("reject", "loss"), [(None, 0.05), (0.02, 0.02)])
def test_a_new_line_loses_its_default_share_or_its_datasheet_s(
    populated_data, reject: float | None, loss: float
) -> None:
    """A new cleaning line loses 5 % of the good seed unless its machine's datasheet says
    otherwise. Its mass yield does not apply: the raw material sets that."""
    data = copy.deepcopy(populated_data)
    spec = next(s for s in data["machine_catalog"] if s["id"] == "SPEC-CLEANER")
    spec["mass_yield"] = tagged(0.9)
    if reject is not None:
        spec["seed_reject_share"] = tagged(reject)
    _, report = simulate_round(FactoryState.model_validate(data), seed=1)
    step = report.step(CLEANING)
    assert step.equipment == "new" and step.lots_processed > 0
    assert step.tons_out == pytest.approx(step.tons_in * 0.49 * (1 - loss))
    assert report.quality.sorted_out_raw_t[CLEANING] == pytest.approx(step.raw_t_out * loss)


def test_raw_seed_is_bought_when_it_enters_processing(populated_data) -> None:
    new_state, report = simulate_round(FactoryState.model_validate(populated_data), seed=1)
    p = new_state.sim_params
    bought = [lot for lot in new_state.lots if lot.purchase_eur is not None]
    assert bought
    for lot in bought:
        assert lot.stage is not FlowStage.RAW_RECEIPT
        assert lot.purchase_eur == pytest.approx(lot.intake_raw_t * p.raw_price(lot.genetic_line))
    waiting = [lot for lot in new_state.lots if lot.stage is FlowStage.RAW_RECEIPT]
    assert all(lot.purchase_eur is None for lot in waiting)  # bought at the window's end
    raw = report.economics.opex_by_category[OpexCategory.RAW_MATERIAL]
    assert raw == pytest.approx(sum(lot.purchase_eur or 0 for lot in bought), abs=0.01)


def test_each_genetic_line_has_its_own_purchase_price(greenfield: FactoryState) -> None:
    p = greenfield.sim_params
    prices = {line: f.value for line, f in p.raw_purchase_eur_per_t_by_line.items()}
    assert set(prices) == set(p.genetic_lines)
    assert len(set(prices.values())) == len(prices)  # they differ
    assert sum(prices.values()) / len(prices) == pytest.approx(3000, abs=10)
    figures = p.raw_purchase_eur_per_t_by_line.values()
    assert all(f.is_todo and "Q-022" in (f.estimate or "") for f in figures)
    # The scenario's prices are the draw: fixed per line, averaging the mean.
    assert drawn_raw_prices(p.genetic_lines, 3000, 0.2) == prices
    assert p.raw_price("GL-UNKNOWN") == 3000  # a line without a price: the mean


def test_a_line_without_a_price_gets_one_drawn(greenfield_data) -> None:
    data = copy.deepcopy(greenfield_data)
    data["sim_params"]["genetic_lines"].append("GL-09")
    p = FactoryState.model_validate(data).sim_params
    drawn = p.raw_purchase_eur_per_t_by_line["GL-09"]
    assert drawn.value == drawn_raw_prices(["GL-09"], 3000, 0.2)["GL-09"] == 3000
    assert "drawn at scenario start" in (drawn.estimate or "")
    assert p.raw_purchase_eur_per_t_by_line["GL-01"].value == 3190  # kept as given
    # Many lines: cut at half and one and a half times the mean, then scaled to it.
    prices = drawn_raw_prices([f"GL-{i:02d}" for i in range(1, 41)], 3000, 0.2)
    assert all(1300 <= v <= 5000 for v in prices.values())
    assert sum(prices.values()) / 40 == pytest.approx(3000, abs=10)


def test_a_state_saved_before_the_yield_model_still_loads(greenfield: FactoryState) -> None:
    data = greenfield.model_dump(mode="json")
    sp = data["sim_params"]
    for key in (
        "inherent_yield_by_stage",
        "legacy_seed_loss_by_stage",
        "seed_loss_by_stage",
        "materials_eur_per_t",
        "raw_purchase_eur_per_t",
        "raw_purchase_sd_share",
        "raw_purchase_eur_per_t_by_line",
    ):
        del sp[key]
    sp["mass_yield"]["cleaning_calibration"] = {"value": 0.85, "estimate": "old"}
    sp["mass_yield"]["grinding"] = {"value": 0.9, "estimate": "old"}
    sp["materials_eur_per_raw_t"] = {"pelleting": {"value": 250, "estimate": "old"}}
    for lot in data["lots"]:
        del lot["intake_raw_t"], lot["purchase_eur"]
        lot["raw_t"] = 33
    state = FactoryState.model_validate(data)
    p = state.sim_params
    assert p.yield_cap == pytest.approx(0.49 * 0.55)
    assert CLEANING not in p.mass_yield and p.materials_value(FlowStage.PELLETING) == 327
    assert set(p.raw_purchase_eur_per_t_by_line) == set(p.genetic_lines)
    assert all(lot.intake_raw_t == lot.raw_t == 33 for lot in state.lots)


def test_a_step_has_a_mass_yield_or_an_inherent_yield(greenfield_data) -> None:
    data = copy.deepcopy(greenfield_data)
    data["sim_params"]["mass_yield"]["grinding"] = tagged(0.9)
    with pytest.raises(ValueError, match="not both"):
        FactoryState.model_validate(data)


def test_legacy_cost_per_unit_with_purchases(greenfield: FactoryState) -> None:
    """Campaign 1 with today's plant: every harvested ton is bought at its line's price
    in the campaign, lost seed books nothing more, and a harvested ton gives about 149
    units. Cost per unit is about 27 EUR, most of it raw material."""
    final, reports = run(greenfield, 20, seed=1)
    [c1, _] = campaign_results(reports)
    own = [lot for lot in final.lots if lot.campaign == 1]
    assert sum(lot.intake_raw_t for lot in own) == pytest.approx(3300, abs=0.5)
    year = [r for r in reports if 8 <= r.round <= 19]
    raw = sum(r.economics.opex_by_category[OpexCategory.RAW_MATERIAL] for r in year)
    assert raw == pytest.approx(sum(lot.purchase_eur or 0 for lot in own), abs=1.0)
    assert all(r.economics.opex_by_category[OpexCategory.WRITE_OFF] == 0 for r in reports)
    sold = [lot for lot in own if lot.status is LotStatus.SHIPPED]
    units_per_t = greenfield.sim_params.units_per_t
    for lot in sold:
        assert lot.tons * units_per_t / lot.intake_raw_t == pytest.approx(149.2, abs=0.1)
    assert c1.cost_per_unit_eur == pytest.approx(28, abs=1.5)
    assert raw / c1.units_sold == pytest.approx(23.7, abs=1.0)
