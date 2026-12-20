"""Price overruns: an estimated price can turn out higher at delivery (SPEC.md#random-events)."""

from __future__ import annotations

from typing import Any

from ubs_sim import FactoryState
from ubs_sim.engine import simulate_round

from .conftest import tagged

LOW_PRICE = {
    "value": 850_000,
    "estimate": "Comparable cleaning lines",
    "interval": [600_000, 1_200_000],
    "confidence": "low",
}


def _due_for_delivery(data: dict[str, Any], price: dict[str, Any], chance: float) -> FactoryState:
    """The populated scenario in round 5, when the cleaner is delivered (no delay)."""
    data["current_round"] = 5
    data["lots"] = [lot for lot in data["lots"] if lot["id"] == "LOT-0001"]
    data["staff"] = [s for s in data["staff"] if s["hired_round"] <= 5]
    data["ledger"]["opex"] = []
    data["machine_catalog"][0]["price_eur"] = price
    data["sim_params"]["delivery_delay_probability"] = tagged(0)
    data["sim_params"]["price_overrun_probability"] = {
        c: tagged(chance) for c in ("low", "medium", "high")
    }
    return FactoryState.model_validate(data)


def _overruns(state: FactoryState) -> list[Any]:
    return [
        e for e in state.ledger.capex_budget.entries if e.description.startswith("price overrun")
    ]


def test_estimated_price_can_rise_at_delivery(populated_data: dict[str, Any]) -> None:
    state = _due_for_delivery(populated_data, LOW_PRICE, chance=1)
    new_state, report = simulate_round(state, seed=3)

    events = [e for e in report.events if e.kind == "price_overrun"]
    assert [e.subject for e in events] == ["M-CLEAN-1"]
    assert "low confidence" in events[0].detail
    [entry] = _overruns(new_state)
    assert 0 < entry.amount_eur <= 0.3 * 850_000  # up to price_overrun_max_share
    assert entry.ref_id == "M-CLEAN-1"
    assert entry.round == 5
    assert entry.useful_life_years is not None  # depreciated with the machine

    # The same state and seed give the same overrun.
    again, _ = simulate_round(state, seed=3)
    assert _overruns(again)[0].amount_eur == entry.amount_eur

    # Only in the round the price becomes final.
    later, report_6 = simulate_round(new_state, seed=3)
    assert not [e for e in report_6.events if e.kind == "price_overrun"]
    assert len(_overruns(later)) == 1


def test_sourced_prices_and_zero_chance_do_not_rise(populated_data: dict[str, Any]) -> None:
    import copy

    sourced = {"value": 850_000, "source": "https://example.com/price-list"}
    state = _due_for_delivery(copy.deepcopy(populated_data), sourced, chance=1)
    new_state, report = simulate_round(state, seed=3)
    assert not _overruns(new_state)
    assert "price_overrun" not in {e.kind for e in report.events}

    state = _due_for_delivery(populated_data, LOW_PRICE, chance=0)
    new_state, _ = simulate_round(state, seed=3)
    assert not _overruns(new_state)


def test_overrun_is_booked_up_to_the_free_budget(populated_data: dict[str, Any]) -> None:
    state = _due_for_delivery(populated_data, LOW_PRICE, chance=1)
    data = state.model_dump(mode="json")
    data["ledger"]["capex_budget"]["budget_eur"] = tagged(state.committed_capex_eur() + 1_000)
    state = FactoryState.model_validate(data)

    new_state, report = simulate_round(state, seed=3)
    [entry] = _overruns(new_state)
    assert entry.amount_eur == 999  # one euro stays free for rounding
    [event] = [e for e in report.events if e.kind == "price_overrun"]
    assert "not booked: the budget is used up" in event.detail
    budget = new_state.ledger.capex_budget
    assert budget.spent_eur <= budget.budget_eur.value


def test_old_states_get_the_default_overrun_parameters(greenfield_data: dict[str, Any]) -> None:
    params = greenfield_data["sim_params"]
    params.pop("price_overrun_probability", None)
    params.pop("price_overrun_max_share", None)
    state = FactoryState.model_validate(greenfield_data)
    p = state.sim_params
    assert {c: f.value for c, f in p.price_overrun_probability.items()} == {
        "low": 0.5,
        "medium": 0.25,
        "high": 0.1,
    }
    assert p.price_overrun_max_share.value == 0.3
    assert all(f.is_estimate for f in p.price_overrun_probability.values())
