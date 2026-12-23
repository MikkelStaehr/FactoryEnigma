"""export-web: a run's states, reports and month logs as JSON for the web front end."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from ubs_sim import FactoryState
from ubs_sim.cli import main
from ubs_sim.engine import simulate_round
from ubs_sim.engine.report import RoundReport
from ubs_sim.export_web import derive, export_run

RUN_ID = "test-run"
ROUNDS = 8


def _start(populated_data: dict[str, Any]) -> FactoryState:
    """The populated plant from round 1: the cleaner is ordered in round 1, delivered
    in round 5 and operational from round 7; legacy cleaning is removed in round 4."""
    data = copy.deepcopy(populated_data)
    data["current_round"] = 1
    data["lots"] = []
    data["staff"] = [s for s in data["staff"] if s.get("hired_round", 1) <= 1]
    data["ledger"] = _ledger_at_round_1(data["ledger"])
    return FactoryState.model_validate(data)


def _ledger_at_round_1(ledger: Any) -> Any:
    """Drop every ledger entry (capex or opex) the fixture posts after round 1."""
    if isinstance(ledger, dict):
        if "round" in ledger and isinstance(ledger["round"], int):
            return ledger
        return {k: _ledger_at_round_1(v) for k, v in ledger.items()}
    if isinstance(ledger, list):
        return [x for x in map(_ledger_at_round_1, ledger) if x.get("round", 1) <= 1]
    return ledger


def _write_run(runs_dir: Path, populated_data: dict[str, Any]) -> list[RoundReport]:
    """A run directory in the agents' layout, played by the simulator alone."""
    run = runs_dir / RUN_ID
    for sub in ("state", "db", "log", "invalid/state"):
        (run / sub).mkdir(parents=True)
    state = _start(populated_data)
    reports = []
    for r in range(1, ROUNDS + 1):
        state, report = simulate_round(state, [], seed=1)
        reports.append(report)
        (run / "state" / f"after_round_{r:02d}.json").write_text(state.model_dump_json())
        if r != 3:  # round 3 has no month log
            (run / "log" / f"round_{r:02d}.md").write_text(f"# Månedslog: runde {r}\n")
    rows = [
        json.dumps({"run_id": RUN_ID, "round": rep.round, "report": rep.model_dump(mode="json")})
        for rep in reports
    ]
    (run / "db" / "round_reports.jsonl").write_text("\n".join(rows) + "\n")
    records = [
        {"run_id": RUN_ID, "round": 1, "mode": "full", "cost_usd": 1.5},  # saved before
        {
            "run_id": RUN_ID,
            "round": 2,
            "mode": "light",
            "cost_usd": 0.4,
            "reserve_eur": 60_000.0,
            "free_after_reserve_eur": 1_000_000.0,
        },
    ]
    (run / "db" / "rounds.jsonl").write_text("\n".join(json.dumps(x) for x in records))
    # A round moved out of the run is not exported.
    (run / "invalid" / "state" / "after_round_09.json").write_text(state.model_dump_json())
    return reports


@pytest.fixture
def exported(tmp_path: Path, populated_data: dict[str, Any]) -> Path:
    _write_run(tmp_path / "runs", populated_data)
    out = tmp_path / "web"
    args = ["--runs-dir", str(tmp_path / "runs"), "--out", str(out)]
    shared = ["--catalog", str(tmp_path / "none"), "--questions", str(tmp_path / "none.md")]
    assert main(["export-web", RUN_ID, *args, *shared]) == 0
    return out


def _round(out: Path, r: int) -> dict[str, Any]:
    return json.loads((out / RUN_ID / f"round_{r:02d}.json").read_text(encoding="utf-8"))


def _machine(data: dict[str, Any], machine_id: str) -> dict[str, Any]:
    return next(m for m in data["derived"]["machines"] if m["id"] == machine_id)


def test_every_round_gets_its_state_report_and_log(exported: Path) -> None:
    files = sorted(p.name for p in (exported / RUN_ID).iterdir())
    rounds = [f"round_{r:02d}.json" for r in range(1, ROUNDS + 1)]
    assert files == ["manifest.json", "registers.json", *rounds]
    r4 = _round(exported, 4)
    assert (r4["round"], r4["year"], r4["month"], r4["campaign"]) == (4, 1, 4, None)
    assert r4["log_md"] == "# Månedslog: runde 4\n"
    assert _round(exported, 3)["log_md"] is None
    # The state and the report load again as they were.
    state = FactoryState.model_validate(r4["state"])
    assert state.current_round == 5
    assert RoundReport.model_validate(r4["report"]).round == 4


def test_the_round_record_carries_the_reserve_when_the_agents_saved_it(exported: Path) -> None:
    assert _round(exported, 1)["record"] == {
        "mode": "full",
        "cost_usd": 1.5,
        "reserve_eur": None,
        "free_after_reserve_eur": None,
    }
    assert _round(exported, 2)["record"]["reserve_eur"] == 60_000.0
    assert _round(exported, 2)["record"]["free_after_reserve_eur"] == 1_000_000.0
    assert _round(exported, 5)["record"]["mode"] is None  # no record at all


def test_machine_and_legacy_status_follow_the_rounds(exported: Path) -> None:
    statuses = [_machine(_round(exported, r), "M-CLEAN-1")["status"] for r in (1, 4, 5, 6, 7, 8)]
    assert statuses == [
        "on_order",
        "on_order",
        "commissioning",
        "commissioning",
        "operational",
        "operational",
    ]
    m = _machine(_round(exported, 1), "M-CLEAN-1")
    assert (m["delivery_round"], m["install_round"], m["ready_round"]) == (5, 5, 7)

    def legacy(r: int) -> str:
        rows = _round(exported, r)["derived"]["legacy"]
        return next(x for x in rows if x["stage"] == "cleaning_calibration")["status"]

    assert [legacy(r) for r in (3, 4, 5)] == ["running", "removing", "removed"]


def test_utility_units_and_flow_order(exported: Path) -> None:
    units = {u["id"]: u for u in _round(exported, 2)["derived"]["utility_units"]}
    # Ordered in round 1 with 1 month lead time and 2 months commissioning.
    assert units["U-POWER-1"]["status"] == "commissioning"
    assert units["U-POWER-1"]["ready_round"] == 4
    flow = [f["stage"] for f in _round(exported, 1)["derived"]["flow"]]
    assert flow[0] == "raw_receipt" and flow[-1] == "shipping"
    assert flow.index("pelleting") < flow.index("storage") < flow.index("coating")


def test_manifest_has_the_calendar_windows_and_every_element(exported: Path) -> None:
    manifest = json.loads((exported / RUN_ID / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["rounds"] == list(range(1, ROUNDS + 1))
    assert len(manifest["calendar"]) == 38
    assert manifest["calendar"][7] == {"round": 8, "year": 1, "month": 8, "campaign": 1}
    windows = [(w["first_round"], w["last_round"]) for w in manifest["campaigns"]]
    assert windows == [(8, 14), (20, 26), (32, 38)]
    build = [(w["first_round"], w["last_round"]) for w in manifest["build_windows"]]
    assert build == [(1, 7), (15, 19), (27, 31)]
    assert manifest["legacy_removal_deadline_round"] == 19
    elements = {e["id"]: e for e in manifest["elements"]}
    cleaner = elements["M-CLEAN-1"]
    assert (cleaner["zone_id"], cleaner["stage"], cleaner["width_m"]) == (
        "Z-PROD",
        "cleaning_calibration",
        3.0,
    )
    assert elements["legacy:cleaning_calibration"]["first_round"] == 1
    assert {"B-MAIN", "Z-PROD", "Z-WH", "BUF-RAW", "U-POWER-1"} <= set(elements)
    index = json.loads((exported / "index.json").read_text(encoding="utf-8"))
    assert [r["run_id"] for r in index["runs"]] == [RUN_ID]


def test_a_machine_under_repair_is_down(populated_data: dict[str, Any]) -> None:
    state = FactoryState.model_validate(populated_data)  # round 9, cleaner operational
    report = RoundReport.model_validate(
        _report_without_events(simulate_round(state, [], seed=1)[1])
    )
    after = state.model_copy(deep=True)
    after.machines[0].down_until = datetime(2027, 10, 3)  # past the end of September
    [row] = derive(after, report, 9)["machines"]
    assert row["status"] == "operational" and row["down"] is True
    [row] = derive(state, report, 9)["machines"]
    assert row["down"] is False


def _report_without_events(report: RoundReport) -> dict[str, Any]:
    data = report.model_dump(mode="json")
    data["events"] = []
    return data


def test_an_earlier_export_is_replaced(tmp_path: Path, populated_data: dict[str, Any]) -> None:
    _write_run(tmp_path / "runs", populated_data)
    out = tmp_path / "web"
    stale = out / RUN_ID / "round_20.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}")
    summary = export_run(tmp_path / "runs" / RUN_ID, out)
    assert summary.rounds == list(range(1, ROUNDS + 1))
    assert not stale.exists()


def test_a_missing_run_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["export-web", "nope", "--runs-dir", str(tmp_path), "--out", str(tmp_path)])
    assert code == 1
    assert "no run directory" in capsys.readouterr().err


def _log_row(round_: int, note: str) -> str:
    data = {"format_version": 1, "round": round_, "language": "da", "summary": note}
    return json.dumps({"run_id": RUN_ID, "round": round_, "data": data})


def test_the_decision_log_is_exported_newest_row_per_round(
    tmp_path: Path, populated_data: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    _write_run(tmp_path / "runs", populated_data)
    rows = [_log_row(1, "live"), _log_row(2, "live"), _log_row(1, "backfilled"), _log_row(12, "x")]
    (tmp_path / "runs" / RUN_ID / "db" / "decision_log.jsonl").write_text("\n".join(rows) + "\n")
    out = tmp_path / "web"
    assert (
        main(["export-web", RUN_ID, "--runs-dir", str(tmp_path / "runs"), "--out", str(out)]) == 0
    )
    assert "decision log: 2 rounds" in capsys.readouterr().out

    data = json.loads((out / RUN_ID / "decisions.json").read_text(encoding="utf-8"))
    assert data["run_id"] == RUN_ID
    assert [(r["round"], r["summary"]) for r in data["rounds"]] == [(1, "backfilled"), (2, "live")]
    manifest = json.loads((out / RUN_ID / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["decision_log_rounds"] == [1, 2]


def test_without_a_decision_log_the_export_says_how_to_build_one(
    capsys: pytest.CaptureFixture[str], exported: Path
) -> None:
    assert not (exported / RUN_ID / "decisions.json").exists()
    manifest = json.loads((exported / RUN_ID / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["decision_log_rounds"] == []
    assert "backfill-decision-log test-run" in capsys.readouterr().out


def test_elements_carry_their_size_and_its_basis(exported: Path) -> None:
    """Machines keep their spec's size; legacy lines, utility units and buffers get a
    display size (the GUI says so), a buffer's from its capacity."""
    manifest = json.loads((exported / RUN_ID / "manifest.json").read_text(encoding="utf-8"))
    elements = {e["id"]: e for e in manifest["elements"]}
    cleaner = elements["M-CLEAN-1"]
    assert cleaner["size_m"] == [cleaner["width_m"], cleaner["depth_m"], cleaner["height_m"]]
    assert cleaner["size_basis"] == "spec"
    assert cleaner["monitors"] is None
    assert elements["legacy:cleaning_calibration"]["size_m"] == [14, 7, 6]
    assert elements["U-POWER-1"]["size_basis"] == "display"
    store = elements["BUF-RAW"]  # a 500 t pallet store: sqrt(500 / 1.2) m square, 5 m high
    assert store["size_m"][0] == pytest.approx(20.412, abs=1e-3)
    assert store["size_m"][2] == 5
    assert store["size_basis"] == "display"


def test_the_round_files_leave_out_the_lots_and_count_them(
    exported: Path, populated_data: dict[str, Any]
) -> None:
    r8 = _round(exported, 8)
    assert r8["state"]["lots"] == []
    assert isinstance(r8["lots_count"], int)
    FactoryState.model_validate(r8["state"])  # still a state


def test_each_round_has_its_campaign_years_cost_per_unit_so_far(exported: Path) -> None:
    """Rounds 1-7 come before the first campaign year (August of year 1)."""
    assert all(_round(exported, r)["derived"]["campaign_year"] is None for r in range(1, 8))
    year = _round(exported, 8)["derived"]["campaign_year"]
    assert (year["campaign"], year["from_round"], year["to_round"]) == (1, 8, 8)
    report = RoundReport.model_validate(_round(exported, 8)["report"])
    from ubs_sim.export_web import campaign_year

    assert campaign_year([report], 8) == year
    assert campaign_year([report], 20) is None  # campaign 2's window has no report


def test_the_space_check_warns_when_a_zone_is_too_small(
    tmp_path: Path, populated_data: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    data = copy.deepcopy(populated_data)
    zone = next(z for z in data["site"]["zones"] if z["id"] == "Z-WH")
    zone["area_m2"]["value"] = 600  # the 500 t store needs (20.4 + 3) x (20.4 + 5) m
    _write_run(tmp_path / "runs", data)
    out = tmp_path / "web"
    assert (
        main(["export-web", RUN_ID, "--runs-dir", str(tmp_path / "runs"), "--out", str(out)]) == 0
    )
    printed = capsys.readouterr().out
    # 600 m2 across the hall's 60 m depth: 10 m wide, less 1.2 m along each wall (a narrow
    # room keeps less free): 7.6 x 57.6 m usable
    assert "warning: zone Z-WH (600 m2, 438 m2 usable) is too small from round 1" in printed
    assert "The simulator has no space check" in printed
    manifest = json.loads((out / RUN_ID / "manifest.json").read_text(encoding="utf-8"))
    [full] = [w for w in manifest["space_warnings"] if w["kind"] == "zone_full"]
    assert (full["zone_id"], full["first_round"], full["elements"]) == ("Z-WH", 1, ["BUF-RAW"])
    assert full["need_m2"] == pytest.approx((20.412 + 3) * (20.412 + 5), abs=1)


def test_the_space_check_finds_line_equipment_away_from_its_line(
    populated_data: dict[str, Any],
) -> None:
    from ubs_sim.export_web import space_check

    data = copy.deepcopy(populated_data)
    sensor = copy.deepcopy(data["machine_catalog"][0])
    sensor.update(id="SPEC-SENSOR", category="inline_sensor", stage=None)
    data["machine_catalog"].append(sensor)
    data["machines"].append(
        {
            "id": "M-SNS-1",
            "spec_id": "SPEC-SENSOR",
            "zone_id": "Z-WH",
            "line_id": "L-CLEAN-1",
            "ordered_round": 2,
        }
    )
    state = FactoryState.model_validate(data)
    report = simulate_round(state, [], seed=1)[1]
    [away] = [w for w in space_check({9: (state, report)}) if w["kind"] == "away_from_line"]
    assert (away["id"], away["zone_id"], away["hosts"], away["host_zones"]) == (
        "M-SNS-1",
        "Z-WH",
        ["M-CLEAN-1"],
        ["Z-PROD"],
    )


def test_the_index_says_what_kind_of_run_it_is(
    tmp_path: Path, populated_data: dict[str, Any]
) -> None:
    from ubs_sim.export_web import run_kind

    run = tmp_path / "runs" / RUN_ID
    _write_run(tmp_path / "runs", populated_data)
    out = tmp_path / "web"
    assert export_run(run, out).kind == "agents"
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert index["runs"][0]["kind"] == "agents"
    (run / "research_catalog").mkdir()  # the mock LLM keeps a catalog per run
    assert export_run(run, out).kind == "mock"
    assert run_kind(run, {}, False) == "sim"
    assert run_kind(run, {1: {"mode": "scripted"}}, True) == "scripted"
