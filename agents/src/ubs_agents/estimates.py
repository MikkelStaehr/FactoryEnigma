"""Estimates and the controller's reserve for estimated prices (SPEC.md#agent-team).

Prices and lead times of process equipment are rarely public. After searching, an
agent may estimate them, with a basis, an interval and a confidence. Equipment
ordered at an estimated price keeps a reserve free in the capex budget, sized by the
estimate's confidence, until it is delivered (buffers, buildings and utility units:
until ready). Then the price is final.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ubs_sim import FactoryState
from ubs_sim.figure import Figure, iter_provenance

# Estimates of these fields need an interval as well as a confidence.
PRICE_AND_LEAD_TIME = {
    "price_eur",
    "maintenance_eur_per_year",
    "lead_time_months",
    "construction_months",
}

DEFAULT_CONFIDENCE = "low"  # an estimate without a confidence counts as low


def estimate_problems(decision: Any, label: str) -> list[str]:
    """Estimates in a decision that lack a confidence, or an interval where one is due."""
    problems = []
    for path, p in iter_provenance(decision):
        if not isinstance(p, Figure) or p.estimate is None:
            continue
        missing = []
        if p.confidence is None:
            missing.append("a confidence (low, medium or high)")
        if path.rsplit(".", 1)[-1] in PRICE_AND_LEAD_TIME and p.interval is None:
            missing.append("an interval [low, high]")
        if missing:
            problems.append(f"{label}: the estimate {path} needs {' and '.join(missing)}")
    return problems


@dataclass
class ReserveItem:
    ref: str
    price_eur: float
    confidence: str
    share: float
    kind: str = ""  # machine, buffer, building or utility (open reserves only)
    element_id: str = ""

    @property
    def reserve_eur(self) -> float:
        return self.price_eur * self.share


def price_reserve(
    ref: str,
    price: Figure | None,
    shares: dict[str, float],
    *,
    kind: str = "",
    element_id: str = "",
) -> ReserveItem | None:
    if price is None or price.estimate is None:
        return None
    confidence = price.confidence or DEFAULT_CONFIDENCE
    return ReserveItem(ref, price.value, confidence, shares[confidence], kind, element_id)


def open_reserves(state: FactoryState, shares: dict[str, float]) -> list[ReserveItem]:
    """Reserves for equipment ordered at an estimated price whose price is not final yet:
    held through the round of delivery (buffers, buildings, utility units: of readiness),
    since the simulator may raise the price in that round (a price overrun)."""
    r = state.current_round
    specs = {s.id: s for s in state.machine_catalog}
    found: list[ReserveItem | None] = []
    for m in state.machines:
        spec = specs.get(m.spec_id)
        delivered = m.delivery_round(spec) if spec else None
        if spec is not None and delivered is not None and delivered >= r:
            found.append(
                price_reserve(
                    f"machine {m.id}", spec.price_eur, shares, kind="machine", element_id=m.id
                )
            )
    for b in state.buffers:
        ready = state.buffer_ready_round(b)
        if b.ordered_round is not None and ready is not None and ready >= r:
            found.append(
                price_reserve(f"buffer {b.id}", b.price_eur, shares, kind="buffer", element_id=b.id)
            )
    for building in state.site.buildings:
        ready = building.ready_round()
        if not building.existing and ready is not None and ready >= r:
            found.append(
                price_reserve(
                    f"building {building.id}",
                    building.price_eur,
                    shares,
                    kind="building",
                    element_id=building.id,
                )
            )
    for unit in state.utilities.units:
        ready = state.utility_unit_ready_round(unit.id)
        if unit.ordered_round is not None and ready is not None and ready >= r:
            found.append(
                price_reserve(
                    f"utility unit {unit.id}",
                    unit.price_eur,
                    shares,
                    kind="utility",
                    element_id=unit.id,
                )
            )
    return [item for item in found if item is not None]


def free_budget_eur(state: FactoryState) -> float:
    return state.ledger.capex_budget.budget_eur.value - state.committed_capex_eur()
