"""Command line.

* ``ubs-sim run SCENARIO --rounds N [--seed S] [--decisions FILE] [--runs N]
  [--save-run DIR]``: ``--save-run`` writes the run in the agents' layout (states and
  round reports), so ``export-web`` can show a scripted plan.
* ``ubs-sim export-web RUN_ID [--runs-dir runs] [--out web/public/runs]``: a run as JSON
  for the web front end (see ``ubs_sim.export_web``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from ubs_sim.engine import campaign_results, run, run_many, simulate_round
from ubs_sim.engine.report import CampaignResult, MonteCarloSummary, RoundReport
from ubs_sim.engine.runner import Plan
from ubs_sim.enums import I45Requirement
from ubs_sim.export_web import CATALOG_DIR, QUESTIONS_FILE, export_run
from ubs_sim.models import FactoryState

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_STAGE_SHORT = {
    "cleaning_calibration": "cleaning",
    "palletizing": "pallet",
}


def load_plan(path: Path) -> Plan:
    """Decisions file: a YAML mapping of round -> list of actions."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {int(round_): list(actions or []) for round_, actions in raw.items()}


def _eur(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f}"


def format_table(reports: list[RoundReport]) -> str:
    header = (
        f"{'Rnd':>3} {'Month':<8} {'Cmp':>3} {'Arrived t':>9} {'Cleaned':>8} {'Pellet':>7} "
        f"{'Lost t':>7} "
        f"{'Sold t':>7} {'Bottleneck':<10} {'Hold':>4} {'MWh':>6} {'Opex EUR':>10} "
        f"{'Capex EUR':>11} {'Budget left':>12} {'EUR/unit':>8} {'I4.5':>4} {'Ev':>3} {'Rej':>3}"
    )
    lines = [header, "-" * len(header)]
    for rep in reports:
        cleaned = rep.steps[0].raw_t_out
        bottleneck = rep.bottleneck.value if rep.bottleneck else "-"
        bottleneck = _STAGE_SHORT.get(bottleneck, bottleneck)
        cpu = rep.economics.cost_per_unit_eur
        lines.append(
            f"{rep.round:>3} {_MONTHS[rep.month - 1]} Y{rep.year:<3} "
            f"{rep.campaign if rep.campaign else '-':>3} {rep.raw_arrived_t:>9,.0f} "
            f"{cleaned:>8,.0f} {rep.campaign_tons_raw:>7,.0f} {rep.raw_written_off_t:>7,.0f} "
            f"{rep.economics.tons_sold:>7,.0f} "
            f"{bottleneck:<10} {rep.lots_in_hold:>4} {rep.energy_kwh / 1000:>6,.0f} "
            f"{_eur(rep.economics.opex_eur):>10} {_eur(rep.economics.capex_eur):>11} "
            f"{_eur(rep.economics.capex_budget_remaining_eur):>12} "
            f"{'-' if cpu is None else f'{cpu:.2f}':>8} {rep.industry45_met:>4} "
            f"{len(rep.events):>3} {len(rep.rejected_decisions):>3}"
        )
    return "\n".join(lines)


def format_campaigns(results: list[CampaignResult]) -> str:
    lines = [
        "",
        "Campaign  Tons (raw, pelleted)  Raw lost t  Units sold  Cost per unit (EUR)  I4.5 met",
    ]
    total = len(I45Requirement)
    for c in results:
        cpu = "-" if c.cost_per_unit_eur is None else f"{c.cost_per_unit_eur:.2f}"
        lines.append(
            f"{c.campaign:>8}  {c.tons_raw:>20,.0f}  {c.raw_written_off_t:>10,.0f}  "
            f"{c.units_sold:>10,.0f}  {cpu:>19}  {f'{c.industry45_met}/{total}':>8}"
        )
    for c in results:
        if not c.industry45:
            continue
        lines += [
            "",
            f"Industry 4.5, campaign {c.campaign} (round {c.industry45_round}): "
            f"{c.industry45_met}/{total}",
        ]
        lines += [
            f"  {'met    ' if s.met else 'not met'}  {s.requirement.value:<22}  {s.reason}"
            for s in c.industry45
        ]
    return "\n".join(lines)


def format_summary(summary: MonteCarloSummary) -> str:
    lines = [
        f"Monte Carlo: {summary.runs} runs, seeds {summary.seed}..{summary.seed + summary.runs - 1}"
        f", {summary.rounds} rounds",
        "",
        "Campaign  Tons (mean +- std)     Cost per unit EUR (mean +- std)  I4.5 met (mean)",
    ]
    for c in summary.campaigns:
        cpu = (
            "-"
            if c.cost_per_unit_eur is None
            else f"{c.cost_per_unit_eur.mean:.2f} +- {c.cost_per_unit_eur.std:.2f}"
        )
        lines.append(
            f"{c.campaign:>8}  {c.tons_raw.mean:>9,.0f} +- {c.tons_raw.std:<7,.0f}  {cpu:>31}  "
            f"{c.industry45_met.mean:>15.1f}"
        )
    budget = summary.capex_budget_remaining_eur
    lines.append(f"\nCapex budget left: {budget.mean:,.0f} +- {budget.std:,.0f} EUR")
    return "\n".join(lines)


def export_web(run_dir: Path, out: Path, catalog: Path, questions: Path) -> int:
    try:
        summary = export_run(run_dir, out, catalog, questions)
    except (FileNotFoundError, ValueError) as exc:
        print(f"export-web: {exc}", file=sys.stderr)
        return 1
    rounds = summary.rounds
    print(
        f"exported {len(rounds)} rounds ({rounds[0]}-{rounds[-1]}) of {summary.run_id} "
        f"to {summary.out_dir} ({summary.bytes_written / 1024:,.0f} KB)"
    )
    for round_, why in sorted(summary.skipped.items()):
        print(f"round {round_} skipped: {why}")
    print("registers: " + ", ".join(f"{n} {what}" for what, n in summary.registers.items()))
    if summary.kind != "agents":
        print(f"a {summary.kind} run: the GUI lists it under test runs")
    for warning in summary.warnings:
        print(f"warning: {warning}")
    if summary.decision_log_rounds:
        print(f"decision log: {len(summary.decision_log_rounds)} rounds -> decisions.json")
    elif summary.scripted:
        print("a scripted run has no agent decisions: the GUI's log view shows no feed")
    else:
        print(
            "no decision log in this run: the GUI's log view stays empty. Build it with "
            f"`uv run --project agents ubs-agents backfill-decision-log {summary.run_id}`"
        )
    return 0


def save_run(
    state: FactoryState, rounds: int, seed: int, plan: Plan, run_dir: Path
) -> list[RoundReport]:
    """Play the plan and write the run as the agents do (``state/after_round_XX.json``,
    ``db/round_reports.jsonl``, ``db/rounds.jsonl`` with mode "scripted"), so
    ``export-web`` reads it. An earlier run in the directory is replaced."""
    run_id = run_dir.name
    for sub in ("state", "db"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    for old in (run_dir / "state").glob("after_round_*.json"):
        old.unlink()
    reports: list[RoundReport] = []
    report_rows, round_rows = [], []
    for _ in range(rounds):
        if state.game_over:
            break
        r = state.current_round
        state, report = simulate_round(state, plan.get(r, []), seed)
        reports.append(report)
        (run_dir / "state" / f"after_round_{r:02d}.json").write_text(
            state.model_dump_json(), encoding="utf-8"
        )
        row = {"run_id": run_id, "round": r, "report": report.model_dump(mode="json")}
        report_rows.append(json.dumps(row))
        round_rows.append(json.dumps({"run_id": run_id, "round": r, "mode": "scripted"}))
    (run_dir / "db" / "round_reports.jsonl").write_text("\n".join(report_rows) + "\n")
    (run_dir / "db" / "rounds.jsonl").write_text("\n".join(round_rows) + "\n")
    return reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ubs-sim", description="UBS Greenfield Sim")
    commands = parser.add_subparsers(dest="command", required=True)
    run_cmd = commands.add_parser("run", help="simulate rounds from a scenario file")
    run_cmd.add_argument("scenario", type=Path, help="scenario YAML (a FactoryState)")
    run_cmd.add_argument("--rounds", type=int, default=1, help="rounds to simulate")
    run_cmd.add_argument("--seed", type=int, default=0, help="random seed")
    run_cmd.add_argument("--decisions", type=Path, help="YAML: round -> list of actions")
    run_cmd.add_argument("--runs", type=int, default=1, help="Monte Carlo runs (seed, seed+1, ...)")
    run_cmd.add_argument("--json", type=Path, help="write the reports (or summary) as JSON")
    run_cmd.add_argument(
        "--save-run",
        type=Path,
        help="write the run directory (state/, db/) for export-web; one run only",
    )
    web_cmd = commands.add_parser(
        "export-web", help="export a run's states, reports and month logs for web/"
    )
    web_cmd.add_argument("run_id", help="a run under --runs-dir")
    web_cmd.add_argument("--runs-dir", type=Path, default=Path("runs"), help="default: runs")
    web_cmd.add_argument(
        "--out", type=Path, default=Path("web/public/runs"), help="default: web/public/runs"
    )
    web_cmd.add_argument(
        "--catalog",
        type=Path,
        default=CATALOG_DIR,
        help=f"the shared research catalog, if the run has none (default: {CATALOG_DIR})",
    )
    web_cmd.add_argument(
        "--questions",
        type=Path,
        default=QUESTIONS_FILE,
        help=f"the shared UBS questions, if the run has none (default: {QUESTIONS_FILE})",
    )
    args = parser.parse_args(argv)

    if args.command == "export-web":
        return export_web(args.runs_dir / args.run_id, args.out, args.catalog, args.questions)

    state = FactoryState.load(args.scenario)
    plan = load_plan(args.decisions) if args.decisions else {}
    if args.runs > 1:
        summary = run_many(state, args.rounds, args.runs, args.seed, plan)
        print(format_summary(summary))
        if args.json:
            args.json.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
        return 0

    if args.save_run:
        reports = save_run(state, args.rounds, args.seed, plan, args.save_run)
    else:
        _, reports = run(state, args.rounds, args.seed, plan)
    print(format_table(reports))
    print(format_campaigns(campaign_results(reports)))
    for rep in reports:
        for rejected in rep.rejected_decisions:
            print(f"round {rep.round}: rejected {rejected.action}: {rejected.detail}")
    if args.json:
        adapter = TypeAdapter(list[RoundReport])
        args.json.write_bytes(adapter.dump_json(reports, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
