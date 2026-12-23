"""Export a run for the web front end (``web/``): JSON files the GUI reads as they are.

A run directory (written by the agent team, ``runs/<run_id>/``) holds

* ``state/after_round_XX.json`` - the factory state after each round,
* ``db/round_reports.jsonl``    - the round reports,
* ``log/round_XX.md``           - the month logs (Danish),
* ``db/rounds.jsonl``           - the round records (mode, cost, the controller's reserve),
* ``db/decision_log.jsonl``     - the agents' structured decision log, one row per round
  (``ubs_agents.decision_log``; ``ubs-agents backfill-decision-log`` writes it for runs
  saved before it existed). The rows are copied as they are.

``invalid/`` (rounds moved out of a run) is not read.

The export writes to ``<out>/<run_id>/``:

* ``manifest.json``  - the calendar (rounds 1-38 with year, month and campaign), the
  campaign and build windows, the legacy removal deadline, the rounds exported, the
  kind of run (agents, mock, scripted, sim), every element that stands in the plant in
  some round with its size (so the GUI can lay out the plant once and keep each element
  in its place over the timeline), and the space check's warnings;
* ``round_XX.json``  - the state (without its lots, which the GUI does not read), the
  report, the month log, the round record's numbers and what the simulator's rules
  derive for the round (status of each machine, legacy line, building, buffer and
  utility unit; the flow order; the campaign year's cost per unit so far);
* ``decisions.json`` - the decision log of the exported rounds, oldest first (only when
  the run has one);
* ``registers.json`` - the orders, the staff and the research catalog as of the last
  exported round (``ubs_sim.export_registers``). The catalog is the run's own
  (``research_catalog/`` and ``questions_for_ubs.md`` in the run directory, as mock runs
  keep them) or else the shared one in ``data/``.

``<out>/index.json`` lists the exported runs. Nothing here changes a state or a report.

The space check: the simulator has no rule for floor space, so a team can put more
equipment in a zone than fits. The export adds up the floor each zone's equipment needs
in each round and warns when it is more than the zone has (``space_check``); the GUI
shows what does not fit in a marked overflow row inside the zone.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ubs_sim import export_registers
from ubs_sim.calendar import campaign_of, campaign_window, delivery_round, year_month
from ubs_sim.engine.report import RoundReport
from ubs_sim.engine.runner import campaign_results
from ubs_sim.enums import BufferKind, FlowStage, MachineCategory, MachineStatus
from ubs_sim.models import FactoryState
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, RULES, TOTAL_ROUNDS

FORMAT_VERSION = 1
CATALOG_DIR = Path("data/research_catalog")  # the shared research catalog (repo root)
QUESTIONS_FILE = Path("data/questions_for_ubs.md")
_STATE_FILE = re.compile(r"^after_round_(\d+)\.json$")
# Stages without machine lines, at their fixed place in the flow (SPEC.md#process-flow).
_BUFFER_STAGES = (FlowStage.RAW_RECEIPT, FlowStage.STORAGE, FlowStage.SHIPPING)

# Display sizes (width x depth x height, m) for elements the model gives no dimensions:
# legacy lines and utility units. Buffers are sized from their capacity. These are not
# model numbers; the GUI draws them and says so (web/README.md#display-only-sizes).
LEGACY_SIZE_M: dict[str, tuple[float, float, float]] = {
    "pre_cleaning": (8, 5, 4),
    "cleaning_calibration": (14, 7, 6),
    "grinding": (8, 5, 4),
    "optical_sorting": (6, 4, 3),
    "steeping": (10, 6, 5),
    "priming": (8, 5, 4),
    "pelleting": (20, 9, 6),
    "coating": (8, 5, 4),
    "packing": (10, 5, 3.5),
    "palletizing": (9, 9, 3),
}
UTILITY_SIZE_M: dict[str, tuple[float, float, float]] = {
    "power": (5, 3, 3),
    "heat": (7, 3.5, 4),
    "compressed_air": (5, 3, 2.6),
    "extraction": (7, 4, 8),
}
_BULK_DENSITY_T_PER_M3 = 0.65  # display only: sizes a silo or bin from its capacity
_WAREHOUSE_T_PER_M2 = 1.2  # display only: floor area of a pallet store
# The space check's floor per element: its footprint with 3 m beside it and a 5 m aisle
# in front (the GUI packs rows with the same gaps). Equipment under 1 m^2 (sensors, kits,
# gateways) is mounted on or stands by its machine and is not counted.
SPACE_BESIDE_M = 3.0
SPACE_AISLE_M = 5.0
SPACE_SMALL_M2 = 1.0
SPACE_WALL_M = 3.0  # kept free along a zone's walls (less in a small room)


@dataclass
class ExportSummary:
    run_id: str
    out_dir: Path
    rounds: list[int]
    skipped: dict[int, str] = field(default_factory=dict)  # round -> why it was left out
    bytes_written: int = 0
    decision_log_rounds: list[int] = field(default_factory=list)
    registers: dict[str, int] = field(default_factory=dict)  # what registers.json holds
    scripted: bool = False  # played from a decisions file (`ubs-sim run --save-run`)
    kind: str = "agents"  # agents, mock, scripted or sim (see run_kind)
    warnings: list[str] = field(default_factory=list)  # the space check's, in words


# ---------------------------------------------------------------------- reading


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _by_round(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The last row per round wins (a round may have been saved again)."""
    return {int(row["round"]): row for row in rows}


def _state_files(run_dir: Path) -> dict[int, Path]:
    found: dict[int, Path] = {}
    state_dir = run_dir / "state"
    if state_dir.is_dir():
        for path in state_dir.iterdir():
            match = _STATE_FILE.match(path.name)
            if match:
                found[int(match.group(1))] = path
    return found


# ---------------------------------------------------------------------- calendar


def calendar() -> list[dict[str, Any]]:
    """Every round of the game with its year, month and campaign (SPEC.md#time)."""
    rows = []
    for r in range(1, TOTAL_ROUNDS + 1):
        year, month = year_month(r)
        rows.append({"round": r, "year": year, "month": month, "campaign": campaign_of(r)})
    return rows


def campaign_windows() -> list[dict[str, int]]:
    return [
        {"campaign": c, "first_round": first, "last_round": last}
        for c in range(1, int(RULES.campaigns.value) + 1)
        for first, last in [campaign_window(c)]
    ]


def build_windows() -> list[dict[str, int]]:
    """The rounds before each campaign window, when cleaning to pelleting stand still
    (SPEC.md#shifts): the time to remove legacy lines and install new equipment."""
    windows = []
    previous_last = 0
    for c in campaign_windows():
        if c["first_round"] > previous_last + 1:
            windows.append({"first_round": previous_last + 1, "last_round": c["first_round"] - 1})
        previous_last = c["last_round"]
    return windows


def _round_end(start: date, round_: int) -> datetime:
    """The first moment after the round (naive, like the simulation clock)."""
    year, month = year_month(round_)
    y = start.year + year - 1 + (month == 12)
    return datetime(y, month % 12 + 1, 1)


# ---------------------------------------------------------------------- derived


def _machines(state: FactoryState, report: RoundReport, r: int) -> list[dict[str, Any]]:
    broken = {e.subject for e in report.events if e.kind == "breakdown"}
    end = _round_end(state.start_date, r)
    short = state.utility_shortfalls(r)
    rows = []
    for m in state.machines:
        spec = state.spec(m.spec_id)
        status = state.machine_status(m, r)
        down_until = m.down_until.replace(tzinfo=None) if m.down_until else None
        rows.append(
            {
                "id": m.id,
                "status": status.value,
                # A breakdown in the round, or a repair still running at its end
                "down": status is MachineStatus.OPERATIONAL
                and (m.id in broken or (down_until is not None and down_until > end)),
                "delivery_round": m.delivery_round(spec),
                "install_round": m.install_round(spec),
                "ready_round": m.ready_round(spec),
                "short_of": [k.value for k in short.get(m.id, [])],
            }
        )
    return rows


def _legacy(state: FactoryState, r: int) -> list[dict[str, Any]]:
    rows = []
    for step in state.process_steps:
        legacy = step.legacy
        if legacy is None:
            continue
        removal = legacy.removal_round
        if legacy.operational_in(r):
            status = "running"
        elif removal == r:
            status = "removing"  # removed during this round (SPEC.md#legacy-equipment)
        else:
            status = "removed"
        rows.append(
            {
                "id": f"legacy:{step.stage.value}",
                "stage": step.stage.value,
                "zone_id": legacy.zone_id,
                "removal_round": removal,
                "status": status,
            }
        )
    return rows


def _buildings(state: FactoryState, r: int) -> list[dict[str, Any]]:
    rows = []
    for b in state.site.buildings:
        ready = b.ready_round()
        if b.existing:
            status = "existing"
        elif ready is None:
            status = "planned"
        elif r < ready:
            status = "under_construction"
        else:
            status = "ready"
        rows.append({"id": b.id, "status": status, "ready_round": ready})
    return rows


def _buffers(state: FactoryState, r: int) -> list[dict[str, Any]]:
    rows = []
    for buf in state.buffers:
        ready = state.buffer_ready_round(buf)
        if ready is None:
            status = "planned"  # its building is not ordered
        elif r < ready:
            status = "on_order"
        else:
            status = "ready"
        rows.append({"id": buf.id, "status": status, "ready_round": ready})
    return rows


def _utility_units(state: FactoryState, r: int) -> list[dict[str, Any]]:
    rows = []
    for unit in state.utilities.units:
        ready = state.utility_unit_ready_round(unit.id)
        delivered = (
            delivery_round(unit.ordered_round, unit.lead_time_months.value)
            if unit.ordered_round is not None
            else None
        )
        if ready is None or delivered is None:
            status = "planned"
        elif r < delivered:
            status = "on_order"
        elif r < ready:
            status = "commissioning"
        else:
            status = "operational"
        rows.append(
            {"id": unit.id, "status": status, "delivery_round": delivered, "ready_round": ready}
        )
    return rows


def _flow(state: FactoryState) -> list[dict[str, Any]]:
    """The stages in flow order: raw receipt, the process steps (added ones in their
    place), storage and shipping."""
    stages = [s.stage for s in state.process_steps] + list(_BUFFER_STAGES)
    ordered = sorted(stages, key=state.flow_position)
    return [
        {
            "stage": s.value,
            "position": state.flow_position(s),
            "has_lines": s.has_lines,
            "optional": s in {step.stage for step in state.process_steps if step.optional},
        }
        for s in ordered
    ]


def derive(state: FactoryState, report: RoundReport, r: int) -> dict[str, Any]:
    """What the simulator's rules say about the plant in round ``r`` (the state after it)."""
    return {
        "machines": _machines(state, report, r),
        "legacy": _legacy(state, r),
        "buildings": _buildings(state, r),
        "buffers": _buffers(state, r),
        "utility_units": _utility_units(state, r),
        "flow": _flow(state),
    }


# ---------------------------------------------------------------------- elements


def _ceiling(state: FactoryState, zone_id: str | None) -> float:
    zone = next((z for z in state.site.zones if z.id == zone_id), None)
    building = next((b for b in state.site.buildings if zone and b.id == zone.building_id), None)
    return building.ceiling_height_m.value if building else 10.0


def buffer_size(kind: BufferKind, capacity_t: float, ceiling: float) -> tuple[float, ...]:
    """A buffer's display size from its capacity: a pallet or bag store as a square
    floor, a silo or bin as a cylinder (diameter x diameter x height)."""
    if kind in (BufferKind.WAREHOUSE, BufferKind.BAG_STORE):
        side = min(30.0, max(6.0, math.sqrt(capacity_t / _WAREHOUSE_T_PER_M2)))
        return (side, side, min(ceiling - 1, 5.0))
    h = max(3.0, min(ceiling - 1.5, 14.0 if kind is BufferKind.SILO else 6.0))
    volume = capacity_t / _BULK_DENSITY_T_PER_M3
    diameter = min(12.0, max(2.0, math.sqrt(4 * volume / (math.pi * h))))
    return (diameter, diameter, h)


def _size(values: tuple[float, ...], basis: str) -> dict[str, Any]:
    return {"size_m": [round(v, 3) for v in values], "size_basis": basis}


def _elements(state: FactoryState, r: int, found: dict[str, dict[str, Any]]) -> None:
    """Add every element of the plant in this state to ``found`` (the latest wins)."""

    def put(key: str, row: dict[str, Any]) -> None:
        first = found.get(key, {}).get("first_round", r)
        found[key] = {**row, "first_round": min(first, r)}

    for b in state.site.buildings:
        put(
            f"building:{b.id}",
            {
                "kind": "building",
                "id": b.id,
                "existing": b.existing,
                "width_m": b.width_m.value,
                "depth_m": b.depth_m.value,
                "ceiling_height_m": b.ceiling_height_m.value,
            },
        )
    for z in state.site.zones:
        put(
            f"zone:{z.id}",
            {
                "kind": "zone",
                "id": z.id,
                "name": z.name,
                "zone_kind": z.kind.value,
                "building_id": z.building_id,
                "area_m2": z.area_m2.value,
            },
        )
    for step in state.process_steps:
        if step.legacy is not None:
            put(
                f"legacy:{step.stage.value}",
                {
                    "kind": "legacy",
                    "id": f"legacy:{step.stage.value}",
                    "stage": step.stage.value,
                    "zone_id": step.legacy.zone_id,
                    **_size(LEGACY_SIZE_M.get(step.stage.value, (8, 5, 4)), "display"),
                },
            )
    line_stages = {line.id: step.stage.value for step in state.process_steps for line in step.lines}
    for m in state.machines:
        spec = state.spec(m.spec_id)
        put(
            f"machine:{m.id}",
            {
                "kind": "machine",
                "id": m.id,
                "spec_id": spec.id,
                "category": spec.category.value,
                "stage": spec.stage.value if spec.stage else line_stages.get(m.line_id or ""),
                "zone_id": m.zone_id,
                "line_id": m.line_id,
                "width_m": spec.width_m.value,
                "depth_m": spec.depth_m.value,
                "height_m": spec.height_m.value,
                "monitors": m.monitors,
                **_size((spec.width_m.value, spec.depth_m.value, spec.height_m.value), "spec"),
            },
        )
    for buf in state.buffers:
        put(
            f"buffer:{buf.id}",
            {
                "kind": "buffer",
                "id": buf.id,
                "buffer_kind": buf.kind.value,
                "zone_id": buf.zone_id,
                "capacity_t": buf.capacity_t.value,
                "from_stage": buf.from_stage.value if buf.from_stage else None,
                "to_stage": buf.to_stage.value if buf.to_stage else None,
                **_size(
                    buffer_size(buf.kind, buf.capacity_t.value, _ceiling(state, buf.zone_id)),
                    "display",
                ),
            },
        )
    for unit in state.utilities.units:
        put(
            f"utility:{unit.id}",
            {
                "kind": "utility",
                "id": unit.id,
                "utility_kind": unit.kind.value,
                "zone_id": unit.zone_id,
                **_size(UTILITY_SIZE_M.get(unit.kind.value, (5, 3, 3)), "display"),
            },
        )


# ---------------------------------------------------------------------- campaign year


def campaign_year(reports: list[RoundReport], r: int) -> dict[str, Any] | None:
    """The cost per unit of the campaign year that round ``r`` belongs to, so far: the
    campaign result (SPEC.md#scoring) over its rounds up to ``r``. None before the first
    campaign year (August of year 1)."""
    for campaign in range(1, int(RULES.campaigns.value) + 1):
        first, _ = campaign_window(campaign)
        if not first <= r <= min(first + 11, TOTAL_ROUNDS):
            continue
        so_far = [rep for rep in reports if rep.round <= r]
        result = next((c for c in campaign_results(so_far) if c.campaign == campaign), None)
        if result is None:
            return None
        return {
            "campaign": campaign,
            "from_round": first,
            "to_round": r,
            "cost_per_unit_eur": result.cost_per_unit_eur,
            "units_sold": result.units_sold,
        }
    return None


# ---------------------------------------------------------------------- space check


def _footprints(state: FactoryState, r: int) -> list[tuple[str, str, float, float]]:
    """(zone, element, width, depth) of the equipment standing in a zone after round
    ``r``: legacy lines until removed, ordered machines and utility units, and buffers."""
    out: list[tuple[str, str, float, float]] = []
    for step in state.process_steps:
        legacy = step.legacy
        if (
            legacy is not None
            and legacy.zone_id
            and (legacy.operational_in(r) or legacy.removal_round == r)
        ):
            w, d, _ = LEGACY_SIZE_M.get(step.stage.value, (8, 5, 4))
            out.append((legacy.zone_id, f"legacy:{step.stage.value}", w, d))
    for m in state.machines:
        if m.zone_id and m.ordered_round is not None:
            spec = state.spec(m.spec_id)
            out.append((m.zone_id, m.id, spec.width_m.value, spec.depth_m.value))
    for buf in state.buffers:
        if buf.zone_id:
            w, d, _ = buffer_size(buf.kind, buf.capacity_t.value, _ceiling(state, buf.zone_id))
            out.append((buf.zone_id, buf.id, w, d))
    for unit in state.utilities.units:
        if unit.zone_id and unit.ordered_round is not None:
            w, d, _ = UTILITY_SIZE_M.get(unit.kind.value, (5, 3, 3))
            out.append((unit.zone_id, unit.id, w, d))
    return [x for x in out if x[2] * x[3] >= SPACE_SMALL_M2]


def floor_needed(width_m: float, depth_m: float) -> float:
    """The floor an element needs in the space check: its footprint with room beside it
    and an aisle in front."""
    return (width_m + SPACE_BESIDE_M) * (depth_m + SPACE_AISLE_M)


def usable_floor(state: FactoryState, zone_id: str) -> float:
    """A zone's floor less the strip kept free along its walls. A zone is a strip across
    its building's depth (as the GUI draws it), so its width is its area over that depth."""
    zone = next(z for z in state.site.zones if z.id == zone_id)
    building = next((b for b in state.site.buildings if b.id == zone.building_id), None)
    area = zone.area_m2.value
    depth = building.depth_m.value if building else math.sqrt(area)
    width = area / depth
    wall = min(SPACE_WALL_M, 0.12 * min(width, depth))
    return max(0.0, width - 2 * wall) * max(0.0, depth - 2 * wall)


def space_check(loaded: dict[int, tuple[FactoryState, RoundReport]]) -> list[dict[str, Any]]:
    """Warnings where the model lets equipment stand without room for it (the simulator
    has no space check):

    * ``zone_full``: the floor the equipment in a zone needs (``floor_needed``) is more
      than the zone's usable floor (``usable_floor``), from the first such round, with
      the round it needs the most;
    * ``away_from_line``: equipment on a line (or a kit monitoring a machine) stands in
      another zone than the line's process machines (or the machine), in the last round.
    """
    warnings: list[dict[str, Any]] = []
    zones: dict[str, dict[str, Any]] = {}
    for r, (state, _) in sorted(loaded.items()):
        area = {z.id: usable_floor(state, z.id) for z in state.site.zones}
        need: dict[str, float] = {}
        ids: dict[str, list[str]] = {}
        for zone_id, element_id, w, d in _footprints(state, r):
            need[zone_id] = need.get(zone_id, 0.0) + floor_needed(w, d)
            ids.setdefault(zone_id, []).append(element_id)
        for zone_id, needed in need.items():
            if zone_id not in area or needed <= area[zone_id]:
                continue
            row = zones.setdefault(
                zone_id,
                {
                    "kind": "zone_full",
                    "zone_id": zone_id,
                    "area_m2": next(z.area_m2.value for z in state.site.zones if z.id == zone_id),
                    "usable_m2": round(area[zone_id]),
                    "first_round": r,
                    "first_need_m2": round(needed),
                    "worst_round": r,
                    "need_m2": 0,
                    "elements": [],
                },
            )
            if needed > row["need_m2"]:
                row.update(worst_round=r, need_m2=round(needed), elements=sorted(ids[zone_id]))
    warnings += [zones[z] for z in sorted(zones)]

    last_state = loaded[max(loaded)][0]
    zone_of = {m.id: m.zone_id for m in last_state.machines}
    process_on: dict[str, list[str]] = {}
    for m in last_state.machines:
        if m.line_id and last_state.spec(m.spec_id).category is MachineCategory.PROCESS:
            process_on.setdefault(m.line_id, []).append(m.id)
    for m in last_state.machines:
        if last_state.spec(m.spec_id).category is MachineCategory.PROCESS:
            continue
        hosts = [m.monitors] if m.monitors else process_on.get(m.line_id or "", [])
        hosts = [h for h in hosts if h in zone_of]
        if hosts and all(zone_of[h] != m.zone_id for h in hosts):
            warnings.append(
                {
                    "kind": "away_from_line",
                    "id": m.id,
                    "zone_id": m.zone_id,
                    "line_id": m.line_id,
                    "hosts": hosts,
                    "host_zones": sorted({zone_of[h] or "-" for h in hosts}),
                }
            )
    return warnings


def warning_text(w: dict[str, Any]) -> str:
    if w["kind"] == "zone_full":
        share = w["need_m2"] / w["usable_m2"] * 100
        return (
            f"zone {w['zone_id']} ({w['area_m2']:,.0f} m2, {w['usable_m2']:,} m2 usable) is too "
            f"small from round {w['first_round']}: its equipment needs about "
            f"{w['first_need_m2']:,} m2 of floor (footprint, {SPACE_BESIDE_M:g} m beside, a "
            f"{SPACE_AISLE_M:g} m aisle in front), {w['need_m2']:,} m2 in round "
            f"{w['worst_round']} ({share:.0f} %). The simulator has no space check; the GUI "
            "shows what does not fit in an overflow row."
        )
    what = f"monitors {w['hosts'][0]}" if not w["line_id"] else f"is on line {w['line_id']}"
    return (
        f"{w['id']} stands in {w['zone_id']} but {what}, whose equipment stands in "
        f"{', '.join(w['host_zones'])}. The simulator does not check where equipment stands."
    )


def run_kind(run_dir: Path, records: dict[int, dict[str, Any]], scripted: bool) -> str:
    """What made the run: ``scripted`` (a decisions file, `ubs-sim run --save-run`),
    ``sim`` (no round records: the simulator alone, a demo), ``mock`` (the agents with
    the mock LLM, which keeps a research catalog per run) or ``agents`` (the real team)."""
    if scripted:
        return "scripted"
    if not records:
        return "sim"
    if (run_dir / "research_catalog").is_dir():
        return "mock"
    return "agents"


# ---------------------------------------------------------------------- registers


def _registers(
    run_id: str,
    run_dir: Path,
    loaded: dict[int, tuple[FactoryState, RoundReport]],
    rounds: list[int],
    catalog_dir: Path,
    questions: Path,
) -> dict[str, Any]:
    last = rounds[-1]
    state, report = loaded[last]
    own = run_dir / "research_catalog"
    pages = own if own.is_dir() else catalog_dir
    prices = pages / export_registers.PRICES_FILE
    if not prices.exists():
        prices = catalog_dir / export_registers.PRICES_FILE
    own_questions = run_dir / "questions_for_ubs.md"
    catalog = export_registers.catalog(
        pages, prices, own_questions if own_questions.exists() else questions
    )
    if pages == own:  # shown as the run's own, not as a path on this machine
        catalog["pages_dir"] = f"{run_id}/research_catalog"
    return {
        "format_version": FORMAT_VERSION,
        "run_id": run_id,
        "round": last,
        "capex_budget_eur": state.ledger.capex_budget.budget_eur.value,
        "orders": export_registers.orders(state, derive(state, report, last), last),
        "staff": export_registers.staff(state, last),
        "operators": export_registers.operators(state, rounds),
        "catalog": catalog,
    }


# ---------------------------------------------------------------------- writing


def _write(path: Path, data: Any, indent: int | None = None) -> int:
    text = json.dumps(
        data, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")
    )
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def _update_index(out_root: Path, entry: dict[str, Any]) -> int:
    path = out_root / "index.json"
    runs: list[dict[str, Any]] = []
    if path.exists():
        runs = json.loads(path.read_text(encoding="utf-8")).get("runs", [])
    runs = [r for r in runs if r.get("run_id") != entry["run_id"]] + [entry]
    runs.sort(key=lambda r: r["run_id"])
    return _write(path, {"format_version": FORMAT_VERSION, "runs": runs}, indent=2)


def export_run(
    run_dir: Path,
    out_root: Path,
    catalog_dir: Path = CATALOG_DIR,
    questions: Path = QUESTIONS_FILE,
) -> ExportSummary:
    """Export ``run_dir`` to ``out_root/<run_id>/``. Raises if the run has no round.

    ``catalog_dir`` and ``questions`` are the shared research catalog and questions file,
    used when the run directory has none of its own."""
    run_dir = Path(run_dir)
    run_id = run_dir.name
    if not run_dir.is_dir():
        raise FileNotFoundError(f"no run directory {run_dir}")

    states = _state_files(run_dir)
    reports = _by_round(_read_jsonl(run_dir / "db" / "round_reports.jsonl"))
    records = _by_round(_read_jsonl(run_dir / "db" / "rounds.jsonl"))
    out_dir = Path(out_root) / run_id
    summary = ExportSummary(run_id=run_id, out_dir=out_dir, rounds=[])
    summary.scripted = bool(records) and all(
        rec.get("mode") == "scripted" for rec in records.values()
    )
    summary.kind = run_kind(run_dir, records, summary.scripted)

    loaded: dict[int, tuple[FactoryState, RoundReport]] = {}
    for r in sorted(set(states) | set(reports)):
        if r not in states:
            summary.skipped[r] = "no state file"
        elif r not in reports:
            summary.skipped[r] = "no round report"
        else:
            state = FactoryState.load(states[r])
            report = RoundReport.model_validate(reports[r]["report"])
            loaded[r] = (state, report)
    if not loaded:
        raise ValueError(f"run {run_id} has no round with both a state and a report")

    out_dir.mkdir(parents=True, exist_ok=True)
    earlier = [out_dir / "decisions.json", out_dir / "registers.json"]
    for old in [*out_dir.glob("round_*.json"), *earlier]:  # an earlier export
        old.unlink(missing_ok=True)

    elements: dict[str, dict[str, Any]] = {}
    reports_so_far = [report for _, report in sorted(loaded.values(), key=lambda x: x[1].round)]
    for r, (state, report) in loaded.items():
        _elements(state, r, elements)
        record = records.get(r, {})
        log_path = run_dir / "log" / f"round_{r:02d}.md"
        year, month = year_month(r)
        data = {
            "format_version": FORMAT_VERSION,
            "run_id": run_id,
            "round": r,
            "year": year,
            "month": month,
            "campaign": campaign_of(r),
            "record": {
                "mode": record.get("mode"),
                "cost_usd": record.get("cost_usd"),
                # None in rounds saved before the agents recorded them
                "reserve_eur": record.get("reserve_eur"),
                "free_after_reserve_eur": record.get("free_after_reserve_eur"),
            },
            "derived": {
                **derive(state, report, r),
                "campaign_year": campaign_year(reports_so_far, r),
            },
            "log_md": log_path.read_text(encoding="utf-8") if log_path.exists() else None,
            "report": report.model_dump(mode="json"),
            # The lots are most of a state (95 % of a late round's file); the GUI does not
            # read them, so they are left out and only counted.
            "state": {**state.model_dump(mode="json", exclude={"lots"}), "lots": []},
            "lots_count": len(state.lots),
        }
        summary.bytes_written += _write(out_dir / f"round_{r:02d}.json", data)
        summary.rounds.append(r)

    # The decision log: a round's newest row wins (a backfill appends a newer one).
    log_rows = _by_round(_read_jsonl(run_dir / "db" / "decision_log.jsonl"))
    log_rounds = [log_rows[r]["data"] for r in summary.rounds if r in log_rows]
    if log_rounds:
        summary.bytes_written += _write(
            out_dir / "decisions.json",
            {"format_version": FORMAT_VERSION, "run_id": run_id, "rounds": log_rounds},
        )
        summary.decision_log_rounds = [d["round"] for d in log_rounds]

    reg = _registers(run_id, run_dir, loaded, summary.rounds, Path(catalog_dir), Path(questions))
    summary.bytes_written += _write(out_dir / "registers.json", reg)
    summary.registers = {
        "orders": len(reg["orders"]),
        "staff": len(reg["staff"]),
        "catalog pages": len(reg["catalog"]["pages"]),
        "price categories": len(reg["catalog"]["price_categories"]),
    }

    first_state = loaded[summary.rounds[0]][0]
    space = space_check(loaded)
    summary.warnings = [warning_text(w) for w in space]
    manifest = {
        "format_version": FORMAT_VERSION,
        "run_id": run_id,
        "scenario": first_state.scenario,
        "start_date": first_state.start_date.isoformat(),
        "seed": loaded[summary.rounds[0]][1].seed,
        "total_rounds": TOTAL_ROUNDS,
        "rounds": summary.rounds,
        "calendar": calendar(),
        "campaigns": campaign_windows(),
        "build_windows": build_windows(),
        "legacy_removal_deadline_round": LEGACY_REMOVAL_DEADLINE,
        "plot": {
            "width_m": first_state.site.plot.width_m.value,
            "depth_m": first_state.site.plot.depth_m.value,
        },
        "kind": summary.kind,
        "elements": sorted(elements.values(), key=lambda e: (e["kind"], e["id"])),
        "space_warnings": space,
        "decision_log_rounds": summary.decision_log_rounds,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    summary.bytes_written += _write(out_dir / "manifest.json", manifest, indent=2)
    summary.bytes_written += _update_index(
        Path(out_root),
        {
            "run_id": run_id,
            "scenario": first_state.scenario,
            "kind": summary.kind,
            "rounds": summary.rounds,
            "exported_at": manifest["exported_at"],
        },
    )
    return summary
