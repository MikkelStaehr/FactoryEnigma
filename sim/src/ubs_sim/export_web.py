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
  campaign and build windows, the legacy removal deadline, the rounds exported, and
  every element that stands in the plant in some round (so the GUI can lay out the
  plant once and keep each element in its place over the timeline);
* ``round_XX.json``  - the state, the report, the month log, the round record's numbers
  and what the simulator's rules derive for the round (status of each machine, legacy
  line, building, buffer and utility unit; the flow order);
* ``decisions.json`` - the decision log of the exported rounds, oldest first (only when
  the run has one);
* ``registers.json`` - the orders, the staff and the research catalog as of the last
  exported round (``ubs_sim.export_registers``). The catalog is the run's own
  (``research_catalog/`` and ``questions_for_ubs.md`` in the run directory, as mock runs
  keep them) or else the shared one in ``data/``.

``<out>/index.json`` lists the exported runs. Nothing here changes a state or a report.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ubs_sim import export_registers
from ubs_sim.calendar import campaign_of, campaign_window, delivery_round, year_month
from ubs_sim.engine.report import RoundReport
from ubs_sim.enums import FlowStage, MachineStatus
from ubs_sim.models import FactoryState
from ubs_sim.rules import LEGACY_REMOVAL_DEADLINE, RULES, TOTAL_ROUNDS

FORMAT_VERSION = 1
CATALOG_DIR = Path("data/research_catalog")  # the shared research catalog (repo root)
QUESTIONS_FILE = Path("data/questions_for_ubs.md")
_STATE_FILE = re.compile(r"^after_round_(\d+)\.json$")
# Stages without machine lines, at their fixed place in the flow (SPEC.md#process-flow).
_BUFFER_STAGES = (FlowStage.RAW_RECEIPT, FlowStage.STORAGE, FlowStage.SHIPPING)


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
            },
        )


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
            "derived": derive(state, report, r),
            "log_md": log_path.read_text(encoding="utf-8") if log_path.exists() else None,
            "report": report.model_dump(mode="json"),
            "state": state.model_dump(mode="json"),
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
        "elements": sorted(elements.values(), key=lambda e: (e["kind"], e["id"])),
        "decision_log_rounds": summary.decision_log_rounds,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    summary.bytes_written += _write(out_dir / "manifest.json", manifest, indent=2)
    summary.bytes_written += _update_index(
        Path(out_root),
        {
            "run_id": run_id,
            "scenario": first_state.scenario,
            "rounds": summary.rounds,
            "exported_at": manifest["exported_at"],
        },
    )
    return summary
