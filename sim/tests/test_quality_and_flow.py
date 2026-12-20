"""Lot quality (germination, waste, sorted-out seed, the sales check), the materials of
lots sold or stopped, and the steps the team can add to the flow (SPEC.md#lot-quality,
SPEC.md#economics, SPEC.md#process-flow)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import apply_decisions, campaign_results, run, simulate_round
from ubs_sim.engine.flow import active_route, feeds, next_on_route
from ubs_sim.enums import FlowStage, LotStatus, OpexCategory

from .conftest import cleaner_spec

OPT = FlowStage.OPTICAL_SORTING


def _with_sorter(data: dict[str, Any], ordered_round: int, **effects: Any) -> FactoryState:
    """The populated plant in round 9 with an optical sorter after grinding, and one lot
    that has just finished grinding on the legacy line."""
    data = copy.deepcopy(data)
    data["process_steps"].append(
        {"stage": "optical_sorting", "lines": [{"id": "L-OPT-1", "name": "Sorter"}]}
    )
    data["machine_catalog"].append(
        cleaner_spec(id="SPEC-OPT", model="Test Sorter", stage="optical_sorting", **effects)
    )
    data["machines"].append(
        {
            "id": "M-OPT-1",
            "spec_id": "SPEC-OPT",
            "zone_id": "Z-WH",
            "line_id": "L-OPT-1",
            "ordered_round": ordered_round,
        }
    )
    data["lots"] = [
        {
            "id": "LOT-G",
            "tons": 10.0,
            "raw_t": 10.0,
            "genetic_line": "GL-A",
            "origin": "FR",
            "status": "queued",
            "stage": "grinding",
            "needs_steeping": False,
            "campaign": 1,
            "germination_pct": 85.0,
        }
    ]
    return FactoryState.model_validate(data)


SORTER = {
    "seed_reject_share": {"value": 0.05, "estimate": "Rejects dead and broken seed"},
    "germination_effect_pts": {"value": 3, "estimate": "Removing dead seed"},
    "mass_yield": {"value": 0.95, "estimate": "Mass kept"},
}


def _lot(state: FactoryState, lot_id: str) -> Any:
    return next(lot for lot in state.lots if lot.id == lot_id)


def test_raw_batches_get_a_germination_and_a_waste_share(greenfield: FactoryState) -> None:
    data = greenfield.model_dump()
    data["current_round"] = 8
    state, _ = simulate_round(FactoryState.model_validate(data), seed=4)
    arrived = [lot for lot in state.lots if lot.id.startswith("L08-")]
    assert arrived and all(lot.campaign == 1 for lot in arrived)
    assert all(0 <= lot.germination_pct <= 100 for lot in arrived)
    mean = sum(lot.germination_pct for lot in arrived) / len(arrived)
    assert mean == pytest.approx(90, abs=2)  # the estimate's mean
    # The same seed draws the same quality.
    again, _ = simulate_round(FactoryState.model_validate(data), seed=4)
    assert [lot.germination_pct for lot in again.lots] == [
        lot.germination_pct for lot in state.lots
    ]


def test_every_ton_of_campaign_1_is_pelleted_stopped_or_unfinished(greenfield_data) -> None:
    """Lots stopped by the germination tests are lost seed. They also leave the legacy
    pelleting line short of work early in the campaign, which today's tight capacity
    cannot make up later; what is not pelleted in time is lost as before."""
    data = copy.deepcopy(greenfield_data)
    # To round 20: a lot on hold at the end of the campaign is stopped after it, and the
    # seed not pelleted in time is lost when campaign 2's seed arrives.
    final, reports = run(FactoryState.model_validate(data), rounds=20, seed=1)
    lots = [lot for lot in final.lots if lot.campaign == 1]
    stopped = [lot for lot in lots if lot.stopped_after is not None]
    early = [lot for lot in stopped if lot.stopped_after.order < FlowStage.PELLETING.order]
    unfinished = [
        lot for lot in lots if lot.status is LotStatus.WRITTEN_OFF and lot.stopped_after is None
    ]
    tons = campaign_results(reports)[0].tons_raw
    assert early  # seed 1 has lots below 80 % at intake
    # Every harvested ton is pelleted, stopped before pelleting or not pelleted in time.
    lost_t = sum(lot.intake_raw_t for lot in early + unfinished)
    assert tons + lost_t == pytest.approx(3300, abs=1.0)
    # Its raw material is still in the lots, or was lost to process loss on the way; the
    # reports list the same losses (SPEC.md#lot-quality).
    own = [w for r in reports for w in r.write_offs if w.campaign == 1]
    process_loss = sum(w.raw_t for w in own if w.kind == "sorted_out")
    assert sum(lot.raw_t for lot in lots) + process_loss == pytest.approx(3300, abs=1.0)
    stopped_t = sum(w.raw_t for w in own if w.kind == "below_germination")
    assert stopped_t == pytest.approx(sum(lot.raw_t for lot in stopped))
    unfinished_t = sum(w.raw_t for w in own if w.kind == "next_campaign")
    assert unfinished_t == pytest.approx(sum(lot.raw_t for lot in unfinished))


def test_a_sorter_sorts_out_seed_and_raises_germination(populated_data) -> None:
    state = _with_sorter(populated_data, ordered_round=1, **SORTER)
    assert OPT in active_route(state, {OPT: "new"})
    new_state, report = simulate_round(state, seed=1)
    lot = _lot(new_state, "LOT-G")
    assert lot.raw_t == pytest.approx(9.5)  # 5 % of the seed sorted out
    assert lot.germination_pct == pytest.approx(88)
    # Every lot through the sorter loses 5 % of its seed: process loss, in harvested-ton
    # equivalents. This round that is LOT-G alone (10 harvested t); the step reports
    # the harvested tons through it.
    step = report.step(OPT)
    assert step.equipment == "new" and step.lots_processed == 1
    assert step.raw_t_out == pytest.approx(10.0)
    assert report.quality.sorted_out_raw_t[OPT] == pytest.approx(0.5)
    # The cleaning and grinding before it lose good seed too; nothing of it is booked
    # again (it was bought), the report says what it was bought for.
    [lost] = [w for w in report.write_offs if w.kind == "sorted_out"]
    assert lost.campaign == 1 and lost.eur == 0 and lost.purchase_eur > 0
    assert lost.raw_t == pytest.approx(sum(report.quality.sorted_out_raw_t.values()))


def test_an_added_step_is_bypassed_until_its_line_runs(populated_data) -> None:
    state = _with_sorter(populated_data, ordered_round=8, **SORTER)  # ready in round 14
    new_state, report = simulate_round(state, seed=1)
    lot = _lot(new_state, "LOT-G")
    assert lot.raw_t == 10.0 and lot.germination_pct == 85.0  # not sorted
    assert lot.stage.order > OPT.order  # went on to pelleting
    assert OPT not in report.quality.sorted_out_raw_t


def test_a_lot_below_the_minimum_is_stopped_at_its_first_test(populated_data) -> None:
    data = copy.deepcopy(populated_data)
    data["lots"][0]["germination_pct"] = 70.0  # LOT-0001: raw, waiting for cleaning
    data["lots"][0]["campaign"] = 1
    new_state, report = simulate_round(FactoryState.model_validate(data), seed=1)
    lot = _lot(new_state, "LOT-0001")
    assert lot.status is LotStatus.WRITTEN_OFF
    assert lot.stopped_after is FlowStage.CLEANING_CALIBRATION  # not ground or pelleted
    tests = [t for t in lot.test_history if t.after_stage is FlowStage.CLEANING_CALIBRATION]
    assert tests and all(t.passed is False and t.germination_pct == 70.0 for t in tests)
    # Nothing is written off: the raw seed was booked at its line's price when it
    # entered cleaning, and cleaning puts in no materials. The report says what the seed
    # still in it was bought for (the new cleaning line lost 5 % of it).
    price = new_state.sim_params.raw_price(lot.genetic_line)
    assert lot.purchase_eur == pytest.approx(lot.intake_raw_t * price)
    assert lot.raw_t == pytest.approx(lot.intake_raw_t * 0.95)
    [w] = [
        w
        for w in report.write_offs
        if w.kind == "below_germination" and w.stage is FlowStage.CLEANING_CALIBRATION
    ]
    assert w.eur == 0 and w.materials_eur == 0
    assert w.purchase_eur == pytest.approx(lot.raw_t * price)
    stopped = report.quality.stopped[FlowStage.CLEANING_CALIBRATION]
    assert stopped.lots >= 1 and stopped.raw_t >= lot.raw_t
    assert stopped.eur == pytest.approx(lot.raw_t * price)  # what it cost and gave nothing for
    assert any(
        e.kind == "below_germination" and "after cleaning_calibration" in e.detail
        for e in report.events
    )


def _two_lots(
    greenfield_data: dict[str, Any], stage: str, status: str, low: str, good: str
) -> FactoryState:
    """Round 3 (off-campaign: coating, packing and palletizing run) with two lots of 6 t
    (from 2 raw t) at ``stage``: ``low`` under the sales minimum, ``good`` above it."""
    data = copy.deepcopy(greenfield_data)
    data["current_round"] = 3
    data["lots"] = [
        {
            "id": lot_id,
            "tons": 6.0,
            "raw_t": 2.0,
            "genetic_line": "GL-A",
            "origin": "FR",
            "status": status,
            "stage": stage,
            "campaign": 1,
            "germination_pct": germination,
        }
        for lot_id, germination in ((low, 70.0), (good, 92.0))
    ]
    return FactoryState.model_validate(data)


def test_a_lot_that_falls_below_later_is_stopped_after_coating(greenfield_data) -> None:
    state = _two_lots(greenfield_data, "pelleting", "stored", low="LOW", good="GOOD")
    new_state, report = simulate_round(state, seed=1)
    low, good = _lot(new_state, "LOW"), _lot(new_state, "GOOD")
    assert low.status is LotStatus.WRITTEN_OFF and low.stopped_after is FlowStage.COATING
    assert good.status is not LotStatus.WRITTEN_OFF and good.stopped_after is None
    [written] = [w for w in report.write_offs if w.kind == "below_germination"]
    assert written.stage is FlowStage.COATING and written.lots == 1
    # The seed treatment put into it is written off (61 EUR per t of pellets, estimate);
    # its raw seed is not (booked when it was bought). GL-A has no price of its own, so
    # the mean applies.
    assert written.materials_eur == pytest.approx(61 * 6.0)
    assert written.eur == pytest.approx(written.materials_eur)
    assert written.purchase_eur == pytest.approx(2.0 * 3000)
    assert report.economics.opex_by_category[OpexCategory.WRITE_OFF] == pytest.approx(written.eur)
    assert report.quality.below_minimum_lots == 1
    # The lot sold books the materials of the steps it went through as opex: seed
    # treatment and packaging (it was pelleted before). The stopped lot's materials are
    # in its write-off only, so they are not booked twice.
    assert good.status is LotStatus.SHIPPED
    assert good.materials_eur == pytest.approx((61 + 15) * 6.0)
    materials = report.economics.opex_by_category[OpexCategory.MATERIALS]
    assert materials == pytest.approx(good.materials_eur)


def test_a_lot_stopped_at_dispatch_books_its_materials_once(greenfield_data) -> None:
    """A lot with no test after its last step is checked before sale: stopped there, its
    packaging is in the write-off and not in the materials opex."""
    state = _two_lots(greenfield_data, "coating", "queued", low="LATE", good="OK")
    new_state, report = simulate_round(state, seed=1)
    late, ok = _lot(new_state, "LATE"), _lot(new_state, "OK")
    assert late.status is LotStatus.WRITTEN_OFF and late.stopped_after is FlowStage.PALLETIZING
    assert ok.status is LotStatus.SHIPPED
    assert late.materials_eur == ok.materials_eur == pytest.approx(15 * 6.0)  # packaging
    [written] = [w for w in report.write_offs if w.kind == "below_germination"]
    assert written.materials_eur == pytest.approx(late.materials_eur)
    opex = report.economics.opex_by_category
    assert opex[OpexCategory.MATERIALS] == pytest.approx(ok.materials_eur)
    assert opex[OpexCategory.WRITE_OFF] == pytest.approx(late.materials_eur)


def test_each_lot_books_its_materials_once_when_sold_or_stopped(greenfield_data) -> None:
    """Campaign 1 and the year after it with legacy lines: each lot sold books the
    materials of the steps it went through as opex, in the round it is sold; each lot
    stopped has them in its write-off (SPEC.md#economics)."""
    final, reports = run(FactoryState.model_validate(greenfield_data), rounds=20, seed=1)
    sold = [lot for lot in final.lots if lot.status is LotStatus.SHIPPED]
    stopped = [lot for lot in final.lots if lot.stopped_after is not None]
    # Materials per ton of pellets sold. The opening stock was pelleted before the game:
    # seed treatment and packaging only. Campaign 1's lots also carry their pelleting
    # material: 327 EUR per t of seed, and pelleting triples the mass.
    per_t = {None: 61 + 15, 1: 327 / 3 + 61 + 15}
    assert {lot.campaign for lot in sold} == {None, 1}
    for lot in sold:
        assert lot.materials_eur == pytest.approx(per_t[lot.campaign] * lot.tons)
    booked = sum(r.economics.opex_by_category[OpexCategory.MATERIALS] for r in reports)
    assert booked == pytest.approx(sum(lot.materials_eur for lot in sold), abs=0.01 * 20)
    written = sum(w.materials_eur for r in reports for w in r.write_offs)
    assert written == pytest.approx(sum(lot.materials_eur for lot in stopped), abs=0.01 * 20)
    assert stopped and not {lot.id for lot in sold} & {lot.id for lot in stopped}
    # Materials enter cost per unit: about 0.42 EUR per unit in campaign 1's year, where
    # most of what is sold is the opening stock (0.74 EUR per unit for a lot through
    # all three steps).
    [c1, _] = campaign_results(reports)
    year = [r for r in reports if 8 <= r.round <= 19]
    materials = sum(r.economics.opex_by_category[OpexCategory.MATERIALS] for r in year)
    assert materials / c1.units_sold == pytest.approx(0.42, abs=0.01)


def test_route_helpers() -> None:
    route = [
        FlowStage.CLEANING_CALIBRATION,
        FlowStage.GRINDING,
        OPT,
        FlowStage.STEEPING,
        FlowStage.PRIMING,
        FlowStage.PELLETING,
    ]
    assert feeds(route, FlowStage.GRINDING, OPT)
    assert feeds(route, OPT, FlowStage.PRIMING)  # steeping can be skipped
    assert not feeds(route, FlowStage.GRINDING, FlowStage.PELLETING)
    assert feeds(route, FlowStage.RAW_RECEIPT, FlowStage.CLEANING_CALIBRATION)


def test_add_and_remove_process_steps(greenfield: FactoryState) -> None:
    add = {"action": "add_process_step", "stage": "priming"}
    state, accepted, rejected = apply_decisions(
        greenfield,
        [
            add,
            add,  # already in the flow
            {"action": "add_process_step", "stage": "grinding"},  # not addable
            {"action": "add_line", "stage": "optical_sorting", "line": {"id": "L-X"}},  # absent
            {"action": "remove_process_step", "stage": "coating"},  # locked
            {"action": "add_line", "stage": "priming", "line": {"id": "L-PRM-1"}},
            {"action": "add_line", "stage": "priming", "line": {"id": "L-PRM-2"}},
            {"action": "add_line", "stage": "priming", "line": {"id": "L-PRM-3"}},  # max 2
        ],
    )
    assert [a.index for a in accepted] == [0, 5, 6]
    reasons = {r.index: r.detail for r in rejected}
    assert "already in the flow" in reasons[1]
    assert "only these steps can be added" in reasons[2]
    assert "add it first with add_process_step" in reasons[3]
    assert "locked process step" in reasons[4]
    assert "at most 2 lines" in reasons[7]
    assert FlowStage.PRIMING in {s.stage for s in state.process_steps}

    removed, ok, _ = apply_decisions(state, [{"action": "remove_process_step", "stage": "priming"}])
    assert ok and FlowStage.PRIMING not in {s.stage for s in removed.process_steps}


def test_a_step_with_machines_cannot_be_removed(populated_data) -> None:
    state = _with_sorter(populated_data, ordered_round=1, **SORTER)
    _, _, rejected = apply_decisions(
        state, [{"action": "remove_process_step", "stage": "optical_sorting"}]
    )
    assert "has machines on its lines (M-OPT-1)" in rejected[0].detail


def test_next_on_route_skips_steeping_for_lots_that_do_not_need_it(populated_data) -> None:
    state = _with_sorter(populated_data, ordered_round=1, **SORTER)
    route = active_route(state, {OPT: "new"})
    lot = _lot(state, "LOT-G")
    lot.stage = OPT
    assert next_on_route(route, lot) is FlowStage.PELLETING
    lot.needs_steeping = True
    assert next_on_route(route, lot) is FlowStage.STEEPING


def _sorter_at(data: dict[str, Any], after: str) -> FactoryState:
    """The populated plant in round 9 with an optical sorter (+5 germination points)
    placed after ``after``, a buffer after it for the germination hold, and the raw lot
    LOT-0001 at 78 % germination, below the 80 % minimum."""
    data = copy.deepcopy(data)
    data["process_steps"].append(
        {"stage": "optical_sorting", "after": after, "lines": [{"id": "L-OPT-1"}]}
    )
    data["machine_catalog"].append(
        cleaner_spec(
            id="SPEC-OPT",
            model="Test Sorter",
            stage="optical_sorting",
            germination_effect_pts={"value": 5, "estimate": "Sorts out dead seed"},
        )
    )
    data["machines"].append(
        {
            "id": "M-OPT-1",
            "spec_id": "SPEC-OPT",
            "zone_id": "Z-WH",
            "line_id": "L-OPT-1",
            "ordered_round": 1,
        }
    )
    data["buffers"].append(
        {
            "id": "BUF-OPT-OUT",
            "kind": "bin",
            "capacity_t": {"value": 400, "estimate": "Test bin"},
            "zone_id": "Z-WH",
            "from_stage": "optical_sorting",
            "to_stage": "grinding" if after == "cleaning_calibration" else "pelleting",
        }
    )
    data["lots"][0].update(germination_pct=78.0, campaign=1)  # LOT-0001, raw
    return FactoryState.model_validate(data)


def test_optical_sorting_after_cleaning_rescues_a_lot(populated_data) -> None:
    """Placed after cleaning, the sorter stands before the first germination test: the
    lot is sorted to 83 % and then tested. Placed after grinding, the test after
    cleaning stops the lot first."""
    early = _sorter_at(populated_data, "cleaning_calibration")
    assert early.flow_position(OPT) < early.flow_position(FlowStage.GRINDING)
    new_state, _ = simulate_round(early, seed=1)
    lot = _lot(new_state, "LOT-0001")
    assert lot.status is not LotStatus.WRITTEN_OFF and lot.stopped_after is None
    assert lot.germination_pct == pytest.approx(83)
    after = {t.after_stage for t in lot.test_history}
    assert OPT in after and FlowStage.CLEANING_CALIBRATION not in after  # sorted, then tested
    assert all(t.passed for t in lot.test_history if t.completed is not None)

    late = _sorter_at(populated_data, "grinding")
    new_state, report = simulate_round(late, seed=1)
    lot = _lot(new_state, "LOT-0001")
    assert lot.status is LotStatus.WRITTEN_OFF
    assert lot.stopped_after is FlowStage.CLEANING_CALIBRATION
    assert lot.germination_pct == pytest.approx(78)  # never reached the sorter
    assert FlowStage.CLEANING_CALIBRATION in report.quality.stopped


def test_an_added_step_has_one_place_among_its_allowed_places(greenfield: FactoryState) -> None:
    state, accepted, rejected = apply_decisions(
        greenfield,
        [
            {
                "action": "add_process_step",
                "stage": "optical_sorting",
                "after": "cleaning_calibration",
            },
            {
                "action": "add_process_step",
                "stage": "optical_sorting",
                "after": "grinding",
            },  # moved?
            {"action": "add_process_step", "stage": "pre_cleaning", "after": "grinding"},  # fixed
            {"action": "add_process_step", "stage": "priming"},  # default place
        ],
    )
    assert [a.index for a in accepted] == [0, 3]
    reasons = {r.index: r.detail for r in rejected}
    assert "already in the flow, after cleaning_calibration (one place at a time" in reasons[1]
    assert "pre_cleaning can stand after raw_receipt, not grinding" in reasons[2]
    steps = {s.stage: s for s in state.process_steps}
    assert steps[OPT].after is FlowStage.CLEANING_CALIBRATION
    assert steps[FlowStage.PRIMING].after is FlowStage.STEEPING
    assert steps[FlowStage.GRINDING].after is None  # locked steps have no place to choose


def test_a_locked_step_has_no_place_to_choose(greenfield_data) -> None:
    data = copy.deepcopy(greenfield_data)
    data["process_steps"][1]["after"] = "raw_receipt"
    with pytest.raises(ValueError, match="locked step: its place is fixed"):
        FactoryState.model_validate(data)
    data = copy.deepcopy(greenfield_data)
    data["process_steps"].append({"stage": "optical_sorting", "after": "packing"})
    with pytest.raises(ValueError, match="can stand after grinding, cleaning_calibration"):
        FactoryState.model_validate(data)
