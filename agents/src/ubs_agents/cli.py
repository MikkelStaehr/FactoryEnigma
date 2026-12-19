"""Command line: ubs-agents run | resume | db init."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ubs_agents.config import AgentConfig
from ubs_agents.env import load_env_files
from ubs_agents.llm.types import LLMClient
from ubs_agents.orchestrator import REPO_ROOT, Orchestrator, RoundSummary
from ubs_agents.store.base import DB_ENV, open_store
from ubs_agents.store.records import RunRecord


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
        questions_file=None if args.mock else REPO_ROOT / "questions_for_ubs.md",
    )
    if args.command == "run":
        run = orchestrator.start(args.scenario, args.rounds, args.seed, args.max_usd, args.run_id)
    else:
        run = orchestrator.resume(args.run_id, args.max_usd, args.rounds)
    _print_run(run, args.runs_dir)
    return 0 if run.status in ("completed", "budget_exhausted") else 1


if __name__ == "__main__":
    sys.exit(main())
