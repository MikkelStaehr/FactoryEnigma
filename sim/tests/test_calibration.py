"""Calibration (SPEC.md#calibration): the first sanity check of the simulator.

Campaign 1 with legacy lines only and no decisions must give about 3,300 t raw seed
finished in pelleting, like today's plant.
"""

from __future__ import annotations

import pytest

from ubs_sim import FactoryState
from ubs_sim.engine import campaign_results, run


@pytest.mark.parametrize("seed", range(1, 6))
def test_campaign_1_with_legacy_only_gives_about_3300_t(
    greenfield: FactoryState, seed: int
) -> None:
    _, reports = run(greenfield, rounds=14, seed=seed)
    [campaign_1] = campaign_results(reports)
    assert campaign_1.tons_raw == pytest.approx(3300, rel=0.10)
    assert all(not r.accepted_decisions and not r.rejected_decisions for r in reports)
    for report in reports[7:]:  # rounds 8-14: the campaign
        assert all(step.equipment == "legacy" for step in report.steps)


def test_today_s_plant_gets_20_percent_of_the_harvest_to_pelleting(
    greenfield: FactoryState,
) -> None:
    """UBS (orally, not confirmed): today's plant turns about 20 % of the harvested raw
    material into seed for pelleting. The raw material allows 27 % at most; the rest is
    today's process loss (SPEC.md#lot-quality)."""
    p = greenfield.sim_params
    assert p.yield_cap == pytest.approx(0.27, abs=0.001)
    assert p.yield_to_pelleting(legacy=True) == pytest.approx(0.20, abs=0.005)
    _, reports = run(greenfield, rounds=14, seed=1)
    yields = [r.quality.yield_to_pelleting for r in reports[7:] if r.quality.yield_to_pelleting]
    assert yields and all(y == pytest.approx(0.20, abs=0.005) for y in yields)
