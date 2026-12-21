"""Command line: ubs-agents run | resume | steer | apply-answers | diagnose-web |
build-price-catalog | db init."""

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
from ubs_agents.research_catalog import PRICES_FILE
from ubs_agents.scenario_values import catalog
from ubs_agents.sources import SourceRegistry
from ubs_agents.steering import terminal_steering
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


def build_price_catalog(args: argparse.Namespace) -> int:
    from datetime import UTC, date, datetime

    from ubs_agents import price_catalog as pc

    config = AgentConfig.load(args.config)
    settings = config.price_catalog
    catalog = pc.PriceCatalog.load(args.out)
    categories = list(pc.CATEGORIES)
    if args.only:
        wanted = [c.strip() for c in args.only.split(",") if c.strip()]
        unknown = sorted(set(wanted) - set(pc.CATEGORY_IDS))
        if unknown:
            sys.exit(
                f"Ukendte kategorier: {', '.join(unknown)}. "
                f"Vælg blandt: {', '.join(pc.CATEGORY_IDS)}."
            )
        categories = [c for c in categories if c.id in wanted]
    if not args.redo:
        done = [c.id for c in categories if c.id in catalog.categories]
        categories = [c for c in categories if c.id not in catalog.categories]
        if done:
            print(f"Allerede i kataloget (--redo researcher dem igen): {', '.join(done)}")
    if not categories:
        print("Intet at researche.")
        return 0
    max_usd = args.max_usd if args.max_usd is not None else settings.max_usd
    estimates = pc.estimate(categories, config)
    print(
        f"{len(categories)} kategori(er) med {settings.model} (effort {settings.effort}), "
        f"op til {settings.web_searches} søgninger og {settings.web_fetches} hentninger hver."
    )
    for e in estimates:
        print(f"  {e.id:<22} værst tænkelige ${e.worst_case_usd:.2f}")
    worst = sum(e.worst_case_usd for e in estimates)
    print(
        f"Værst tænkelige i alt: ${worst:.2f} (budgetvagtens grænse før hvert kald; et "
        f"genforsøg kan komme oveni). Loft: ${max_usd:.2f}."
    )
    if args.dry_run:
        return 0
    budget = BudgetGuard(max_usd, max_usd)
    caller = AgentCaller(
        run_id="price-catalog",
        round_=0,
        config=config,
        llm=_llm(config, args.mock),
        budget=budget,
        registry=SourceRegistry(),
        spec_text="",
        briefing="",
    )
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    records = args.runs_dir / "_price_catalog" / f"{stamp}.jsonl"
    try:
        outcomes = pc.build(caller, catalog, categories, date.today(), records)
    except AccountBlocked as exc:
        print(f"Stoppet: {exc}\nDet færdige er gemt i {_display(args.out)}.")
        return 1
    for o in outcomes:
        if o.problem:
            print(f"  {o.id:<22} ikke gemt: {o.problem}")
            continue
        print(f"  {o.id:<22} {o.items} pris(er), {o.sources} kilde(r), ${o.cost_usd:.2f}")
        for note in o.notes:
            print(f"    - {note}")
    print(
        f"\nI alt ${budget.spent_run:.2f}. Katalog: {_display(args.out)}. "
        f"Rå kald: {_display(records)}"
    )
    return 0 if all(not o.problem for o in outcomes) else 1


def steer(args: argparse.Namespace) -> int:
    from ubs_agents import steering

    try:
        path = steering.answer(
            args.runs_dir, args.run_id, args.verdict, args.begrundelse, args.item
        )
    except (ValueError, LookupError) as exc:
        print(f"Intet svar skrevet: {exc}")
        return 1
    print(f"Styregruppens svar er skrevet ({_display(path)}); kørslen fortsætter.")
    return 0


def backfill_decision_log(args: argparse.Namespace) -> int:
    """Build the structured decision log of a run saved before the table existed."""
    from ubs_agents.decision_log import backfill, record, stored_registry
    from ubs_agents.research_catalog import ResearchCatalog

    store = open_store(args.runs_dir)
    if store.get_run(args.run_id) is None:
        sys.exit(f"ukendt kørsel {args.run_id}")
    have = {r.round for r in store.list_decision_logs(args.run_id)}
    if have and not args.force:
        sys.exit(
            f"kørslen har allerede en beslutningslog for runde {min(have)}-{max(have)}; "
            "brug --force for at bygge den igen"
        )
    run_questions = args.runs_dir / args.run_id / "questions_for_ubs.md"
    questions = QuestionsFile.load(run_questions if run_questions.exists() else QUESTIONS_PATH)
    run_catalog = args.runs_dir / args.run_id / "research_catalog"
    research = ResearchCatalog.load(run_catalog if run_catalog.exists() else CATALOG_PATH)
    logs = backfill(
        store,
        args.run_id,
        args.runs_dir,
        registry=stored_registry(store, args.run_id, research),
        questions=questions,
    )
    store.add_decision_logs([record(args.run_id, log) for log in logs])
    for log in logs:
        translated = sum(1 for d in log.decisions if d.rationale.translated) + sum(
            1 for r in log.rejections if r.reason.translated
        )
        print(
            f"runde {log.round:>2}: {len(log.decisions)} beslutninger, "
            f"{len(log.rejections)} afvist, {len(log.disagreements)} uenigheder, "
            f"{len(log.research)} research, {len(log.estimates)} estimater "
            f"({translated} begrundelser på {log.language})"
        )
    print(f"{len(logs)} runder skrevet til beslutningsloggen for {args.run_id}")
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
        cmd.add_argument(
            "--no-escalation",
            action="store_true",
            help="do not ask the steering committee: the controller's rejection stands",
        )
        cmd.add_argument(
            "--steer-timeout",
            type=float,
            metavar="MINUTES",
            help="minutes the steering committee has to answer; then the controller's "
            "rejection stands and the log says so (default: steering_timeout_minutes)",
        )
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

    price_cmd = commands.add_parser(
        "build-price-catalog",
        help="research a price basis per equipment category once and write "
        "data/research_catalog/prices.yaml (real API calls)",
    )
    price_cmd.add_argument("--only", help="comma-separated categories (default: all missing)")
    price_cmd.add_argument("--redo", action="store_true", help="research saved categories again")
    price_cmd.add_argument("--dry-run", action="store_true", help="show the price only")
    price_cmd.add_argument("--max-usd", type=float, help="default: price_catalog.max_usd")
    price_cmd.add_argument("--out", type=Path, default=CATALOG_PATH / PRICES_FILE)
    price_cmd.add_argument("--config", type=Path, help="agent config YAML")
    price_cmd.add_argument("--runs-dir", type=Path, default=REPO_ROOT / "runs")
    price_cmd.add_argument("--mock", action="store_true", help="mock LLM: no API calls")

    steer_cmd = commands.add_parser(
        "steer", help="answer the steering committee's question a waiting run asks"
    )
    steer_cmd.add_argument("run_id")
    steer_cmd.add_argument("verdict", choices=["godkend", "afvis", "approve", "reject"])
    steer_cmd.add_argument("--begrundelse", "--reason", dest="begrundelse", required=True)
    steer_cmd.add_argument("--item", help="the question's key, when several wait")
    steer_cmd.add_argument("--runs-dir", type=Path, default=Path("runs"))

    backfill_cmd = commands.add_parser(
        "backfill-decision-log",
        help="build the structured decision log of an older run from its saved rows (no API calls)",
    )
    backfill_cmd.add_argument("run_id")
    backfill_cmd.add_argument("--runs-dir", type=Path, default=Path("runs"))
    backfill_cmd.add_argument("--force", action="store_true", help="build it again")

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
    if args.command == "build-price-catalog":
        return build_price_catalog(args)
    if args.command == "steer":
        return steer(args)
    if args.command == "backfill-decision-log":
        return backfill_decision_log(args)

    config = AgentConfig.load(args.config)
    if args.language:
        config.log_language = args.language
    if args.steer_timeout is not None:
        if args.steer_timeout < 0:
            sys.exit("--steer-timeout must be 0 minutes or more")
        config.steering_timeout_minutes = args.steer_timeout
    store = open_store(args.runs_dir)
    orchestrator = Orchestrator(
        config=config,
        llm=_llm(config, args.mock),
        store=store,
        runs_dir=args.runs_dir,
        on_round=_print_round,
        questions_file=None if args.mock else QUESTIONS_PATH,
        catalog_dir=None if args.mock else CATALOG_PATH,
        steering=None
        if args.no_escalation
        else terminal_steering(args.runs_dir, config.steering_timeout_minutes),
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
