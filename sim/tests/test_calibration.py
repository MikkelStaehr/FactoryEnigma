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
