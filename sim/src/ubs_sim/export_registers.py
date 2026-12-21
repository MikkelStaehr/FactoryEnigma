"""The registers of an exported run (``registers.json``): its orders, its staff and the
research catalog it worked from, for the log view's tabs in ``web/``.

Everything here is read from the last exported state and computed with the simulator's
own rules, so the GUI only shows it:

* ``orders`` - every machine, utility unit, buffer and new building the team ordered,
  with its dates, its status in the last round, its price Figure and, once the price is
  final (machines on delivery; the rest when ready), the price overrun booked and the
  final price (SPEC.md#random-events);
* ``staff`` - every staff member with the cost of a month, the cost up to the last round
  and the cost centre (project roles and consultants are capex, operations roles opex,
  SPEC.md#staff-and-wages); ``operators`` - the shift crews' wages per round (opex);
* ``catalog`` - the research catalog's pages (one per fetched datasheet or product page),
  the price catalog (``prices.yaml``: categories, items and whole-plant benchmarks) and
  the answered UBS questions on prices, which come before the catalog.

Who proposed an order, why a person was hired and the controller's reserve come from the
decision log (``decisions.json``), which the GUI joins by id.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ubs_sim.calendar import delivery_round
from ubs_sim.enums import CostCenter, OpexCategory
from ubs_sim.figure import Figure
from ubs_sim.models import FactoryState

PRICES_FILE = "prices.yaml"
OVERRUN_PREFIX = "price overrun: "  # the capex entry's description (engine/runner.py)


def _figure(value: Figure | None) -> dict[str, Any] | None:
    return None if value is None else value.model_dump(mode="json", exclude_none=True)


def _status(derived: dict[str, Any], key: str, element_id: str) -> str | None:
    return next((row["status"] for row in derived[key] if row["id"] == element_id), None)


# ---------------------------------------------------------------------- orders


def orders(state: FactoryState, derived: dict[str, Any], r: int) -> list[dict[str, Any]]:
    """Every ordered asset in the state after round ``r`` (``derived``: its statuses)."""
    overruns: dict[str, tuple[float, int]] = {}
    for e in state.ledger.capex_budget.entries:
        if e.ref_id is not None and e.description.startswith(OVERRUN_PREFIX):
            amount, first = overruns.get(e.ref_id, (0.0, e.round))
            overruns[e.ref_id] = (amount + e.amount_eur, min(first, e.round))

    rows: list[dict[str, Any]] = []

    def add(row: dict[str, Any], price: Figure | None, final_round: int | None) -> None:
        final = final_round is not None and final_round <= r
        overrun, overrun_round = overruns.get(row["id"], (0.0, None))
        value = price.value if price is not None else None
        rows.append(
            {
                **row,
                "price": _figure(price),
                "confidence": (price.confidence or "low") if price and price.estimate else None,
                "price_final": final,
                "final_round": final_round,
                "overrun_eur": round(overrun, 2),
                "overrun_round": overrun_round,
                "overrun_share": round(overrun / value, 4) if value else None,
                "final_price_eur": round(value + overrun, 2) if final and value else None,
            }
        )

    line_stages = {line.id: step.stage.value for step in state.process_steps for line in step.lines}
    for m in state.machines:
        if m.ordered_round is None:
            continue
        spec = state.spec(m.spec_id)
        delivered = m.delivery_round(spec)
        stage = spec.stage.value if spec.stage else line_stages.get(m.line_id or "")
        add(
            {
                "kind": "machine",
                "id": m.id,
                "what": spec.model,
                "category": spec.category.value,
                "supplier": spec.manufacturer,
                "model": spec.model,
                "spec_id": spec.id,
                "stage": stage,
                "line_id": m.line_id,
                "zone_id": m.zone_id,
                "ordered_round": m.ordered_round,
                "delivery_round": delivered,
                "delay_rounds": m.delay_rounds,
                "install_round": m.install_round(spec),
                "ready_round": m.ready_round(spec),
                "status": _status(derived, "machines", m.id),
            },
            spec.price_eur,
            delivered,
        )
    for u in state.utilities.units:
        if u.ordered_round is None:
            continue
        ready = state.utility_unit_ready_round(u.id)
        add(
            {
                "kind": "utility",
                "id": u.id,
                "what": u.description,
                "category": u.kind.value,
                "supplier": None,
                "model": None,
                "spec_id": None,
                "stage": None,
                "line_id": None,
                "zone_id": u.zone_id,
                "ordered_round": u.ordered_round,
                "delivery_round": delivery_round(u.ordered_round, u.lead_time_months.value),
                "delay_rounds": 0,
                "install_round": None,
                "ready_round": ready,
                "status": _status(derived, "utility_units", u.id),
            },
            u.price_eur,
            ready,
        )
    for b in state.buffers:
        if b.ordered_round is None:
            continue  # stands from the start of the scenario
        ready = state.buffer_ready_round(b)
        add(
            {
                "kind": "buffer",
                "id": b.id,
                "what": b.name or b.kind.value,
                "category": b.kind.value,
                "supplier": None,
                "model": None,
                "spec_id": None,
                "stage": b.from_stage.value if b.from_stage else None,
                "line_id": None,
                "zone_id": b.zone_id,
                "ordered_round": b.ordered_round,
                "delivery_round": None,
                "delay_rounds": 0,
                "install_round": None,
                "ready_round": ready,
                "status": _status(derived, "buffers", b.id),
                "capacity_t": b.capacity_t.value,
            },
            b.price_eur,
            ready,
        )
    for bld in state.site.buildings:
        if bld.existing or bld.ordered_round is None:
            continue
        ready = bld.ready_round()
        add(
            {
                "kind": "building",
                "id": bld.id,
                "what": bld.name,
                "category": "building",
                "supplier": None,
                "model": None,
                "spec_id": None,
                "stage": None,
                "line_id": None,
                "zone_id": None,
                "ordered_round": bld.ordered_round,
                "delivery_round": None,
                "delay_rounds": 0,
                "install_round": None,
                "ready_round": ready,
                "status": _status(derived, "buildings", bld.id),
            },
            bld.price_eur,
            ready,
        )
    return sorted(rows, key=lambda x: (x["ordered_round"], x["kind"], x["id"]))


# ---------------------------------------------------------------------- staff


def staff(state: FactoryState, r: int) -> list[dict[str, Any]]:
    """Every staff member, with the cost of a month and the cost up to round ``r``."""
    rows = []
    for s in state.staff:
        center = s.cost_center
        rows.append(
            {
                "id": s.id,
                "name": s.name,
                "role": s.role.value,
                "wage_class": s.wage_class.value,
                "hourly_rate_dkk": s.hourly_rate_dkk,
                "hours_per_month": s.hours_per_month,
                "specialty": s.specialty,
                "hired_round": s.hired_round,
                "left_round": s.left_round,
                "employed": s.employed_in(r),
                "monthly_cost_eur": round(s.monthly_cost_eur(s.hired_round), 2),
                "cost_to_date_eur": round(sum(s.monthly_cost_eur(x) for x in range(1, r + 1)), 2),
                "cost_center": center.value,
                # project wages are paid from the capex budget, operations wages are opex
                "booked_as": "capex" if center is CostCenter.PROJECT else "opex",
            }
        )
    return rows


def operators(state: FactoryState, rounds: list[int]) -> dict[str, Any]:
    """The shift crews' wages per round: the round's operations staff opex less the wages
    of the operations roles hired by name (maintenance manager, shift supervisors)."""
    booked: dict[int, float] = {}
    for e in state.ledger.opex:
        if e.category is OpexCategory.OPERATIONS_STAFF:
            booked[e.round] = booked.get(e.round, 0.0) + e.amount_eur
    by_round = [
        {
            "round": x,
            "eur": round(
                max(booked.get(x, 0.0) - state.staff_cost_eur(x, CostCenter.OPERATIONS), 0.0), 2
            ),
        }
        for x in rounds
    ]
    return {
        "by_round": by_round,
        "total_eur": round(sum(row["eur"] for row in by_round), 2),
        "last_eur": by_round[-1]["eur"] if by_round else 0.0,
    }


# ---------------------------------------------------------------------- the catalog

# Answered UBS questions on prices come before the price catalog. The same rule as
# ubs_agents.price_catalog.ubs_price_answers (the agents' test checks that the two agree;
# the simulator cannot import the agents).
_PRICE_WORDS = re.compile(r"pris|price|tilbud|quote|kost|cost|eur\b", re.IGNORECASE)
_QUESTION = re.compile(r"^### (Q-\d+): (.*)$")
_FIELD = re.compile(r"^- ([^:]+): ?(.*)$")
_ANSWER = "Svar fra UBS"
_AFFECTS = "Påvirker"

# Words that tie a UBS answer to a price category (Danish and English, lower case).
CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "cleaning_calibration": ("rense", "rensning", "kalibrer", "cleaning", "calibration"),
    "grinding": ("slibning", "sliber", "grinding", "polisher"),
    "steeping": ("steeping", "priming", "udblød"),
    "pelleting": ("piller", "pellet"),
    "coating": ("coating", "coater", "bejdse"),
    "packing": ("pakning", "pakkelinje", "packing", "bagger"),
    "palletizing": ("pallete", "palletiz", "palletis"),
    "storage": ("silo", "buffer"),
    "utilities": (
        "transformer",
        "kedel",
        "boiler",
        "trykluft",
        "kompressor",
        "compressor",
        "udsugning",
        "extraction",
    ),
    "lab": ("laboratori", "spireskab", "røntgen", "x-ray"),
    "building": ("bygning", "byggeri", "building", "hal pr", "hall per"),
}


def ubs_price_answers(path: Path) -> list[dict[str, str]]:
    """The answered questions in a questions file (data/questions_for_ubs.md) that are
    about prices or costs: id, question, answer and what it affects."""
    if not path.exists():
        return []
    found: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    last_field: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        heading = _QUESTION.match(line)
        if heading:
            current = {
                "id": heading[1],
                "question": heading[2].strip(),
                "answer": "",
                "affects": "",
            }
            found.append(current)
            last_field = None
            continue
        if current is None:
            continue
        field = _FIELD.match(line)
        if field:
            last_field = {_ANSWER: "answer", _AFFECTS: "affects"}.get(field[1].strip())
            if last_field:
                current[last_field] = field[2].strip()
        elif line.startswith("  ") and last_field:
            current[last_field] += " " + line.strip()
        elif line.startswith("#"):
            current, last_field = None, None
    return [q for q in found if q["answer"] and _PRICE_WORDS.search(q["question"])]


def _about(question: dict[str, str], category: str) -> bool:
    text = f"{question['question']} {question['answer']} {question['affects']}".lower()
    return any(word in text for word in CATEGORY_WORDS.get(category, ()))


def _load(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None


def catalog(catalog_dir: Path, prices_path: Path, questions_path: Path) -> dict[str, Any]:
    """The research catalog's pages, the price catalog and the UBS answers on prices."""
    pages = []
    for path in sorted(catalog_dir.glob("*.yaml")) if catalog_dir.is_dir() else []:
        if path.name == PRICES_FILE:
            continue
        data = _load(path)
        if not isinstance(data, dict) or not data.get("url"):
            continue
        pages.append(
            {
                "id": data.get("id") or path.stem,
                "supplier": data.get("supplier"),
                "url": data["url"],
                "title": data.get("title"),
                "fetched": str(data["fetched"]) if data.get("fetched") else None,
                "run_id": data.get("run_id"),
                "round": data.get("round"),
                "agent_id": data.get("agent_id"),
                "pdf": bool(data.get("pdf")),
                "notes": data.get("notes"),
                "products": [
                    {
                        "model": p.get("model"),
                        "kind": p.get("kind"),
                        "stages": list(p.get("stages") or []),
                        "figures": list(p.get("figures") or []),
                    }
                    for p in data.get("products") or []
                    if isinstance(p, dict)
                ],
            }
        )
    pages.sort(key=lambda p: ((p["supplier"] or "").lower(), p["id"]))

    answers = ubs_price_answers(questions_path)
    prices = _load(prices_path) if prices_path.exists() else None
    prices = prices if isinstance(prices, dict) else {}
    categories = []
    for c in prices.get("categories") or []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id", ""))
        categories.append(
            {
                "id": cid,
                "name": c.get("name") or cid,
                "researched": str(c["researched"]) if c.get("researched") else None,
                "searched": c.get("searched"),
                "items": list(c.get("items") or []),
                "ubs_answers": [q["id"] for q in answers if _about(q, cid)],
            }
        )
    return {
        "pages_dir": str(catalog_dir),
        "prices_file": str(prices_path) if prices_path.exists() else None,
        "pages": pages,
        "price_categories": categories,
        "benchmarks": list(prices.get("whole_plant_benchmarks") or []),
        "ubs_price_answers": answers,
    }
