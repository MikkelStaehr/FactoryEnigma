"""Command line: ubs-agents run | resume | apply-answers | diagnose-web | db init."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ubs_agents import answers
from ubs_agents.budget import BudgetGuard
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.env import load_env_files
from ubs_agents.llm.types import AccountBlocked, LLMClient
from ubs_agents.orchestrator import (
    CATALOG_PATH,
    QUESTIONS_PATH,
    REPO_ROOT,
    SPEC_PATH,
    Orchestrator,
    RoundSummary,
)
from ubs_agents.scenario_values import catalog
from ubs_agents.sources import SourceRegistry
from ubs_agents.store.base import DB_ENV, open_store
from ubs_agents.store.records import RunRecord
from ubs_agents.ubs_questions import QuestionsFile

SCENARIO_PATH = REPO_ROOT / "data" / "greenfield_start.yaml"


def _llm(config: AgentConfig, mock: bool) -> LLMClient:
    if mock:
        from ubs_agents.llm.mock import MockLLM

        return MockLLM()
    from ubs_agents.llm.anthropic_client import AnthropicLLM

    try:
        return AnthropicLLM(config)
    except Exception as exc:  # missing credentials surface here
        sys.exit(
            f"Cannot create the Anthropic client ({exc}). Set ANTHROPIC_API_KEY or run "
            "`ant auth login`, or use --mock."
        )


def _print_round(summary: RoundSummary) -> None:
    print(
        f"round {summary.round:>2} ({summary.mode}): {summary.decisions} decision(s), "
        f"{summary.rejected} rejected, ${summary.cost_usd:.2f} -> {summary.log_path}"
    )


def _print_run(run: RunRecord, runs_dir: Path) -> None:
    print(
        f"\nrun {run.id}: {run.status}, spent ${run.spent_usd:.2f} of ${run.max_usd:.2f}, "
        f"last completed round {run.last_completed_round}"
    )
    if run.note:
        print(f"note: {run.note}")
    print(f"logs: {runs_dir / run.id / 'log'}")
    if run.status == "budget_exhausted":
        print(f"resume with: ubs-agents resume {run.id} --max-usd <new total>")
    if run.status == "account_blocked":
        print(
            "The API refuses this account's calls (see the note): raise the usage limit, "
            "fix billing or the key in the Claude Console, then resume with: "
            f"ubs-agents resume {run.id}"
        )


def _display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def apply_answers(args: argparse.Namespace) -> int:
    questions = QuestionsFile.load(args.questions)
    pending = questions.pending()
    if not pending:
        print(f"Ingen nye svar fra UBS i {_display(args.questions)}.")
        return 0
    questions_text = args.questions.read_text(encoding="utf-8")
    scenario_text = args.scenario.read_text(encoding="utf-8")
    values = catalog(scenario_text)
    cache = (
        args.runs_dir
        / "_cache"
        / (f"answers_plan_{answers.plan_key(questions_text, scenario_text)}.json")
    )
    plan = answers.load_plan(cache, pending)
    if plan is None or not args.apply:
        config = AgentConfig.load(args.config)
        budget = BudgetGuard(args.max_usd, args.max_usd)
        caller = AgentCaller(
            run_id="apply-answers",
            round_=0,
            config=config,
            llm=_llm(config, args.mock),
            budget=budget,
            registry=SourceRegistry(),
            spec_text="",
            briefing="",
        )
        try:
            fresh, errors = answers.make_plan(caller, pending, scenario_text)
        except AccountBlocked as exc:
            print(f"Intet er ændret: {exc}")
            return 1
        cost = sum(r.cost_usd for r in caller.records)
        print(answers.preview(fresh, values, _display(args.scenario)))
        print(f"\nPris for at læse svarene: ${cost:.4f}")
        if errors:
            print("Bemærk: " + "; ".join(errors))
        answers.save_plan(fresh, cache)
        if args.apply:
            print(
                "\nFilerne er ændret siden sidste visning, så intet er ændret. Se ændringerne "
                "ovenfor, og kør `ubs-agents apply-answers --apply` igen."
            )
            return 1
        print(
            "\nIntet er ændret endnu. Kør `uv run --project agents ubs-agents apply-answers "
            "--apply` for at gennemføre præcis disse ændringer."
        )
        return 0
    print(answers.preview(plan, values, _display(args.scenario)))
    done = answers.apply_plan(plan, questions, args.scenario, args.spec)
    cache.unlink(missing_ok=True)
    print("\nAnvendt:")
    print("\n".join(f"- {line}" for line in done))
    print(f"Ændret: {_display(args.scenario)}, {_display(args.spec)}, {_display(args.questions)}.")
    return 0


def diagnose_web(args: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from ubs_agents import diagnose
    from ubs_agents.budget import BudgetExceeded

    config = AgentConfig.load(args.config)
    model = args.model or config.models.default
    if model not in config.web_tools.models:
        sys.exit(f"{model} gets no web tools in the config (web_tools.models).")
    kind = "fetch" if args.url else "search"
    target = args.url or args.query or diagnose.DEFAULT_QUERY
    tools = args.tool or list(diagnose.TOOLS[kind])
    wrong = [t for t in tools if diagnose.kind_of(t) != kind]
    if wrong:
        sys.exit(f"{', '.join(wrong)} is not a web_{kind} tool (use --url for web_fetch).")
    budget = BudgetGuard(args.max_usd, args.max_usd)
    outcomes = []
    for tool in tools:
        try:
            outcomes.append(diagnose.run_one(config, tool, target, args.uses, model, budget))
        except BudgetExceeded as exc:
            print(f"{tool}: ikke kørt ({exc})")
        except AccountBlocked as exc:
            print(f"{tool}: stoppet, {exc}")
            break
    if not outcomes:
        return 1
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = args.runs_dir / "_diagnostics" / f"web_{kind}_{stamp}.json"
    diagnose.save(outcomes, target, model, path)
    print(diagnose.comparison(outcomes, target, model, args.uses))
    print(f"\nI alt ${budget.spent_run:.4f}. Rå værktøjsblokke: {_display(path)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ubs-agents", description="UBS Greenfield Sim agents")
    commands = parser.add_subparsers(dest="command", required=True)

    run_cmd = commands.add_parser("run", help="play rounds with the agent team")
    run_cmd.add_argument("scenario", type=Path)
    run_cmd.add_argument("--rounds", type=int, default=1)
    run_cmd.add_argument("--seed", type=int, default=0)
    run_cmd.add_argument("--max-usd", type=float, required=True, help="hard cap for the run")
    run_cmd.add_argument("--run-id")

    resume_cmd = commands.add_parser("resume", help="continue a run from its last saved round")
    resume_cmd.add_argument("run_id")
    resume_cmd.add_argument("--max-usd", type=float, help="new total cap for the run")
    resume_cmd.add_argument("--rounds", type=int, help="new total number of rounds")

    for cmd in (run_cmd, resume_cmd):
        cmd.add_argument("--config", type=Path, help="agent config YAML")
        cmd.add_argument("--runs-dir", type=Path, default=Path("runs"))
        cmd.add_argument("--mock", action="store_true", help="mock LLM: no API calls, no cost")
        cmd.add_argument("--language", choices=["da", "en"], help="month log language")

    answers_cmd = commands.add_parser(
        "apply-answers",
        help="show which model values UBS's answers change; --apply makes the changes",
    )
    answers_cmd.add_argument("--questions", type=Path, default=QUESTIONS_PATH)
    answers_cmd.add_argument("--scenario", type=Path, default=SCENARIO_PATH)
    answers_cmd.add_argument("--spec", type=Path, default=SPEC_PATH)
    answers_cmd.add_argument("--apply", action="store_true", help="make the changes shown")
    answers_cmd.add_argument("--max-usd", type=float, default=0.25)
    answers_cmd.add_argument("--config", type=Path, help="agent config YAML")
    answers_cmd.add_argument("--runs-dir", type=Path, default=REPO_ROOT / "runs")
    answers_cmd.add_argument("--mock", action="store_true", help="mock LLM: no API calls")

    diag_cmd = commands.add_parser(
        "diagnose-web",
        help="run the same web search (or fetch, with --url) on each tool version and "
        "compare (real API calls)",
    )
    target = diag_cmd.add_mutually_exclusive_group()
    target.add_argument("--query", help="search query (default: the Petkus datasheet search)")
    target.add_argument("--url", help="fetch this URL with each web_fetch version instead")
    diag_cmd.add_argument(
        "--tool",
        action="append",
        choices=[
            "web_search_20260209",
            "web_search_20250305",
            "web_fetch_20260209",
            "web_fetch_20250910",
        ],
        help="tool version to test (repeatable; default: both versions of the kind)",
    )
    diag_cmd.add_argument("--uses", type=int, default=3, help="max_uses per call")
    diag_cmd.add_argument("--model", help="default: models.default in the config")
    diag_cmd.add_argument("--max-usd", type=float, default=0.5)
    diag_cmd.add_argument("--config", type=Path, help="agent config YAML")
    diag_cmd.add_argument("--runs-dir", type=Path, default=REPO_ROOT / "runs")

    db_cmd = commands.add_parser("db", help="database commands")
    db_cmd.add_argument("action", choices=["init"])

    args = parser.parse_args(argv)
    load_env_files()  # .env.local, then .env; never overrides the environment

    if args.command == "db":
        url = os.environ.get(DB_ENV)
        if not url:
            sys.exit(f"Set {DB_ENV} to a Postgres connection string first.")
        from ubs_agents.store.postgres import PostgresStore

        PostgresStore(url).init_schema()
        print("database tables are ready")
        return 0
    if args.command == "apply-answers":
        return apply_answers(args)
    if args.command == "diagnose-web":
        return diagnose_web(args)

    config = AgentConfig.load(args.config)
    if args.language:
        config.log_language = args.language
    store = open_store(args.runs_dir)
    orchestrator = Orchestrator(
        config=config,
        llm=_llm(config, args.mock),
        store=store,
        runs_dir=args.runs_dir,
        on_round=_print_round,
        questions_file=None if args.mock else QUESTIONS_PATH,
        catalog_dir=None if args.mock else CATALOG_PATH,
    )
    if not args.mock:
        waiting = QuestionsFile.load(QUESTIONS_PATH).pending()
        if waiting:
            print(
                f"Bemærk: {len(waiting)} svar fra UBS er ikke anvendt på modelværdierne endnu "
                f"({', '.join(q.id for q in waiting)}). Kør `ubs-agents apply-answers`. "
                "Teamet får svarene i briefingen."
            )
    if args.command == "run":
        run = orchestrator.start(args.scenario, args.rounds, args.seed, args.max_usd, args.run_id)
    else:
        run = orchestrator.resume(args.run_id, args.max_usd, args.rounds)
    _print_run(run, args.runs_dir)
    return 0 if run.status in ("completed", "budget_exhausted") else 1


if __name__ == "__main__":
    sys.exit(main())
