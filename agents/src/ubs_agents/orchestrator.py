"""Runs the team round by round: team work, simulation, log and notebook.

State is saved after every completed round. A run stops cleanly when the next call
might break the run budget; ``resume`` continues from the last completed round.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ubs_agents import decision_log, monthlog
from ubs_agents.briefing import briefing, research_sections
from ubs_agents.budget import BudgetExceeded, BudgetGuard
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.estimates import ReserveItem, free_budget_eur, open_reserves
from ubs_agents.llm.types import AccountBlocked, LLMClient
from ubs_agents.notebook import update_notebook, with_known_facts
from ubs_agents.price_catalog import PriceCatalog, catalog_file
from ubs_agents.research_catalog import ResearchCatalog
from ubs_agents.retro import (
    campaign_overview,
    check_numbers,
    flagged_count,
    retro_campaign,
    retro_digest,
    retro_lessons,
    retro_since,
    write_retro,
)
from ubs_agents.roles import active_agents
from ubs_agents.scenario_values import ScenarioValue, catalog, format_number
from ubs_agents.schemas import Notebook, RetroSubmission, TextSubmission
from ubs_agents.sources import RetrievedSource, SourceRegistry, normalize
from ubs_agents.stages import RoundWork, TeamRound, apply_steering
from ubs_agents.steering import Steering
from ubs_agents.store.base import Store
from ubs_agents.store.records import RoundRecord, RoundReportRecord, RunRecord, now
from ubs_agents.ubs_questions import QuestionsFile
from ubs_sim import FactoryState
from ubs_sim.engine import RoundReport, simulate_round

REPO_ROOT = Path(__file__).resolve().parents[3]
SPEC_PATH = REPO_ROOT / "SPEC.md"
QUESTIONS_PATH = REPO_ROOT / "data" / "questions_for_ubs.md"
CATALOG_PATH = REPO_ROOT / "data" / "research_catalog"

SPEC_SYSTEM = "You compress game rules for an AI team without losing any rule or number."
SPEC_TASK = """# Compress these game rules
Rewrite the SPEC below as a compact reference for the team: keep every rule, number,
deadline, constraint, formula and decision type; drop prose, rationale and history.
Use terse bullet points under the same section headings. Stay under 1,200 words.
Call submit_text with the compressed SPEC.

{spec}"""


@dataclass
class RoundSummary:
    round: int
    mode: str
    decisions: int
    rejected: int
    cost_usd: float
    log_path: Path


def new_run_id(scenario: Path, seed: int) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return f"{stamp}-{scenario.stem}-s{seed}-{secrets.token_hex(2)}"


def compressed_spec(
    caller_factory: Callable[[], AgentCaller], cache_dir: Path, spec_path: Path = SPEC_PATH
) -> str:
    """The SPEC compressed once by the summarizer model, cached on disk by content hash."""
    spec = spec_path.read_text(encoding="utf-8")
    caller = caller_factory()
    model = caller.config.models.summarizer
    key = hashlib.sha256((spec + model).encode()).hexdigest()[:16]
    namespace = caller.llm.cache_namespace  # never share a mock's output with real runs
    cache = cache_dir / f"spec_{namespace}_{key}.md"
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    try:
        sub, errors = caller.call(
            agent=None,
            stage="spec",
            task=SPEC_TASK.format(spec=spec),
            submission=TextSubmission,
            tool_name="submit_text",
            tool_description="Submit the compressed SPEC as markdown.",
            effort=caller.config.effort.summarizer,
            system=(SPEC_SYSTEM,),
            include_briefing=False,
            max_tokens=caller.config.limits.spec_max_tokens,
        )
    except BudgetExceeded as exc:
        if exc.scope == "run":
            raise
        sub, errors = None, ["budget"]
    if sub is None or errors:
        return spec  # the full SPEC still works, it just costs more tokens
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(sub.text, encoding="utf-8")
    return sub.text


class Orchestrator:
    def __init__(
        self,
        *,
        config: AgentConfig,
        llm: LLMClient,
        store: Store,
        runs_dir: Path,
        on_round: Callable[[RoundSummary], None] | None = None,
        questions_file: Path | None = None,
        catalog_dir: Path | None = None,
        steering: Steering | None = None,
    ) -> None:
        self.config = config
        self.llm = llm
        self.store = store
        self.runs_dir = Path(runs_dir)
        self.on_round = on_round
        # The shared data/questions_for_ubs.md; None keeps a copy per run (mock runs, tests).
        self.questions_file = questions_file
        # The shared data/research_catalog; None keeps a catalog per run (mock runs, tests).
        self.catalog_dir = catalog_dir
        # The steering committee for escalated orders; None lets the controller's
        # rejection stand (--no-escalation, tests).
        self.steering = steering

    def catalog_path(self, run_id: str) -> Path:
        return self.catalog_dir or self.runs_dir / run_id / "research_catalog"

    def questions_path(self, run_id: str) -> Path:
        return self.questions_file or self.runs_dir / run_id / "questions_for_ubs.md"

    # ------------------------------------------------------------------ entry points

    def start(
        self, scenario: Path, rounds: int, seed: int, max_usd: float, run_id: str | None = None
    ) -> RunRecord:
        state = FactoryState.load(scenario)
        run = RunRecord(
            id=run_id or new_run_id(scenario, seed),
            scenario=str(scenario),
            seed=seed,
            max_usd=max_usd,
            target_rounds=rounds,
            start_round=state.current_round,
            log_language=self.config.log_language,
            config=self.config.model_dump(mode="json"),
        )
        self.store.save_run(run)
        return self._play(run, state, None, Notebook())

    def resume(self, run_id: str, max_usd: float | None, rounds: int | None) -> RunRecord:
        run = self.store.get_run(run_id)
        if run is None:
            raise ValueError(f"unknown run {run_id!r}")
        if max_usd is not None:
            run.max_usd = max_usd
        if rounds is not None:
            run.target_rounds = rounds
        run.status = "running"
        run.note = None
        last = run.last_completed_round
        if last is None:
            state, report, notebook = FactoryState.load(run.scenario), None, Notebook()
        else:
            state = self.store.load_state(run.id, last)
            report_row = self.store.get_report(run.id, last)
            round_row = self.store.get_round(run.id, last)
            report = RoundReport.model_validate(report_row.report) if report_row else None
            notebook = Notebook.model_validate(round_row.notebook) if round_row else Notebook()
        return self._play(run, state, report, notebook)

    # ------------------------------------------------------------------ the loop

    def _play(
        self,
        run: RunRecord,
        state: FactoryState,
        report: RoundReport | None,
        notebook: Notebook,
    ) -> RunRecord:
        budget = BudgetGuard(run.max_usd, self.config.limits.max_usd_per_round, run.spent_usd)
        registry = SourceRegistry()
        for row in self.store.list_sources(run.id):  # earlier rounds' sources stay citable
            registry.retrieved.setdefault(
                normalize(row.url),
                RetrievedSource(row.url, row.title, row.kind, row.round, row.agent_id),
            )
            if row.kind == "fetch":
                registry.fetched.add(normalize(row.url))
        research = ResearchCatalog.load(self.catalog_path(run.id))
        for entry in research.entries.values():  # valid sources without a new fetch
            registry.add_catalog(entry.url, entry.title, entry.round, entry.agent_id)
        last_round = run.start_round + run.target_rounds - 1
        values = catalog(Path(run.scenario).read_text(encoding="utf-8"))
        try:
            budget.start_round()
            spec_caller = self._caller(run, state.current_round, budget, registry, "", "")
            spec_text = compressed_spec(lambda: spec_caller, self.runs_dir / "_cache")
            self.store.add_messages(spec_caller.records)
            stopped = False
            played_now = 0  # rounds played in this call (run or resume)
            while not state.game_over and state.current_round <= last_round:
                played = state.current_round
                if played_now and self._too_little_left(run, budget, played):
                    stopped = True
                    break
                state, report, notebook = self._round(
                    run,
                    state,
                    report,
                    notebook,
                    budget,
                    registry,
                    spec_text,
                    values,
                    research,
                    first=played == run.start_round,  # not the first round after a resume
                )
                run.last_completed_round = played
                run.spent_usd = budget.spent_run
                run.updated_at = now()
                self.store.save_run(run)
                played_now += 1
            if not stopped:
                run.status = "completed"
        except BudgetExceeded as exc:
            run.status = "budget_exhausted"
            run.note = str(exc)
        except AccountBlocked as exc:
            # The round under way is neither finished nor simulated; its paid calls are
            # recorded. `resume` continues after the last completed round.
            run.status = "account_blocked"
            run.note = str(exc)
        except Exception as exc:
            run.status = "failed"
            run.note = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            run.spent_usd = budget.spent_run
            run.updated_at = now()
            self.store.save_run(run)
        return run

    def _too_little_left(self, run: RunRecord, budget: BudgetGuard, round_: int) -> bool:
        """Stop between rounds when the run's budget cannot pay a whole round (the round
        cap), so no round is paid for and left unplayed. The first round of a run or a
        resume always starts: the caller chose its cap."""
        cap = self.config.limits.max_usd_per_round
        left = budget.run_left()
        if left >= cap:
            return False
        run.status = "budget_exhausted"
        run.note = (
            f"stopped before round {round_}: ${left:.2f} left of ${run.max_usd:.2f}, less "
            f"than one round's cap (${cap:.2f})"
        )
        return True

    def _escalate(self, run: RunRecord, work: RoundWork) -> None:
        """Ask the steering committee about the escalated orders, before the simulation."""
        if not work.escalations:
            return
        if self.steering is None:
            work.notes += [
                f"steering committee not asked (--no-escalation): the controller's rejection "
                f"of {e.key} stands"
                for e in work.escalations
            ]
            return
        for esc in work.escalations:
            esc.answer, esc.reason = self.steering(esc, run.id)
            if esc.timed_out:
                work.notes.append(
                    f"steering committee did not answer {esc.key} within the time limit: "
                    "the controller's rejection stands"
                )
                continue
            verdict = "approved" if esc.answer == "approve" else "rejected"
            work.notes.append(f"steering committee {verdict} {esc.key}: {esc.reason}")
        apply_steering(work)

    def _previous(self, run_id: str, round_: int) -> str | None:
        """Last round's decisions for the project manager's look back (None in round 1)."""
        if round_ <= 1:
            return None
        lines = decision_log.round_summary(self.store, run_id, round_ - 1)
        if lines is None:
            return "(not recorded in this run)"
        return "\n".join(f"- {line}" for line in lines) or "(no decisions)"

    def _retro(
        self,
        run: RunRecord,
        caller: AgentCaller,
        team: TeamRound,
        campaign: int,
        material: monthlog.Material,
        report: RoundReport,
        notebook: Notebook,
        state: FactoryState,
    ) -> tuple[RetroSubmission, dict[str, list[list[str]]]] | None:
        """The project manager's retro of the campaign whose result is final now, and the
        numbers in it that deviate from the simulator's campaign overview."""
        r = report.round
        since = retro_since(campaign)
        reports = [report]
        rounds: dict[int, list[str]] = {}
        for x in range(1, r):
            row = self.store.get_report(run.id, x)
            if row is not None:
                reports.append(RoundReport.model_validate(row.report))
            lines = decision_log.round_summary(self.store, run.id, x) if x >= since else []
            if lines:
                rounds[x] = lines
        now_log = decision_log.assemble(
            round_=r,
            language=run.log_language,
            material=decision_log.material_dict(material),
            story=None,
            titles={},
            ubs=[],
            mode=None,
            mode_reason=None,
            cost_usd=None,
        ).model_dump(mode="json")
        rounds[r] = decision_log.summary_lines(now_log)
        disagreements = decision_log.disagreement_lines(self.store, run.id, range(since, r))
        disagreements += [
            f"round {r}: {d['topic']} -> {d.get('winner') or 'no winner'}: {d['why']}"
            for d in material.disagreements
        ]
        overview = campaign_overview(campaign, reports, state)
        digest = retro_digest(overview, rounds, disagreements, notebook)
        sub = write_retro(caller, team.pm, campaign, r, digest, team.work.notes)
        if sub is None:
            return None
        flags = check_numbers(sub, overview)
        bad = flagged_count(flags)
        if bad:
            team.work.notes.append(
                f"campaign {campaign} retro: {bad} number(s) deviate from the simulator's "
                "campaign overview (more than 10 %): "
                + "; ".join(x for points in flags.values() for p in points for x in p)
            )
        return sub, flags

    def _save_decision_log(
        self,
        run: RunRecord,
        r: int,
        work: RoundWork,
        material: monthlog.Material,
        story: Any,
        ubs: list[Any],
        registry: SourceRegistry,
        cost: float,
        reserves: list[ReserveItem],
    ) -> None:
        data = decision_log.material_dict(material)
        urls = {u for x in data["research"] for u in x["sources"]} | {
            s["url"] for s in data["sources"]
        }
        log = decision_log.assemble(
            round_=r,
            language=run.log_language,
            material=data,
            story=story.model_dump(mode="json"),
            titles={u: registry.title(u) for u in urls},
            ubs=decision_log.ubs_rows(ubs),
            mode=work.mode,
            mode_reason=work.mode_reason,
            cost_usd=cost,
            reserves=reserves,
        )
        self.store.add_decision_logs([decision_log.record(run.id, log)])

    def _caller(
        self,
        run: RunRecord,
        round_: int,
        budget: BudgetGuard,
        registry: SourceRegistry,
        spec_text: str,
        brief: str,
    ) -> AgentCaller:
        return AgentCaller(
            run_id=run.id,
            round_=round_,
            config=self.config,
            llm=self.llm,
            budget=budget,
            registry=registry,
            spec_text=spec_text,
            briefing=brief,
        )

    def _round(
        self,
        run: RunRecord,
        state: FactoryState,
        report: RoundReport | None,
        notebook: Notebook,
        budget: BudgetGuard,
        registry: SourceRegistry,
        spec_text: str,
        values: dict[str, ScenarioValue],
        research: ResearchCatalog,
        first: bool,
    ) -> tuple[FactoryState, RoundReport, Notebook]:
        r = state.current_round
        started = now()
        budget.start_round()
        limits = self.config.limits
        notebook = with_known_facts(notebook, self.config.known_facts, limits.notebook_max_facts)
        questions_path = self.questions_path(run.id)
        questions = QuestionsFile.load(questions_path)
        shares = self.config.estimate_reserve
        prices = PriceCatalog.load(catalog_file(self.catalog_path(run.id)))
        brief = briefing(
            state, report, notebook, questions, shares, None, None, self.config, prices
        )
        extra = research_sections(state, research, self.config.suppliers, self.config, report)
        caller = self._caller(run, r, budget, registry, spec_text, brief)
        caller.research_briefing = extra
        agents = active_agents(state)
        campaign = retro_campaign(r)
        team = TeamRound(
            caller,
            state,
            report,
            agents,
            self.config,
            first_round_of_run=first,
            notebook=notebook,
            catalog=research,
            previous=self._previous(run.id, r),
            retro_round=campaign is not None,
        )
        try:
            work = team.run()
        finally:  # what was spent is recorded even if the round is aborted
            self.store.add_messages(caller.records)
            caller.records = []

        self._escalate(run, work)
        new_state, new_report = simulate_round(state, work.decisions, seed=run.seed)

        material = monthlog.gather(work, new_report, state)
        try:
            retro = None
            flags: dict[str, list[list[str]]] = {}
            if campaign is not None:
                done = self._retro(
                    run, caller, team, campaign, material, new_report, notebook, new_state
                )
                if done is not None:
                    retro, flags = done
            if retro is not None:
                material.retro = {
                    "campaign": campaign,
                    "round": r,
                    "file": f"log/retro_campaign_{campaign}.md",
                    **retro.model_dump(include={"went_well", "do_differently", "learned"}),
                    "flags": flags,
                }
            story = monthlog.narrative(
                caller,
                material,
                run.log_language,
                self.config.limits.log_max_questions,
                existing=[q.text for q in questions.all],
                values=values,
            )
            new_notebook = update_notebook(
                caller,
                notebook,
                work,
                new_report,
                retro_lessons(campaign, retro, flags) if retro is not None and campaign else None,
            )
        finally:  # recorded even if the round stops here (nothing else is saved)
            self.store.add_messages(caller.records)
            caller.records = []
        messages = self.store.list_messages(run.id, r)

        ubs = []
        for item in story.ubs_questions:
            affects = ", ".join(
                f"`{p}` (nu {format_number(values[p].value)})" for p in item.affects
            )
            new = questions.add(item.question, item.estimate, affects, run.id, r)
            ubs.append((item, new or questions.find(item.question), new is not None))
        if any(new for _, _, new in ubs):
            questions.save()
        try:
            ubs_file = str(questions_path.resolve().relative_to(REPO_ROOT))
        except ValueError:
            ubs_file = questions_path.name
        reserves = open_reserves(new_state, shares)
        held = sum(x.reserve_eur for x in reserves)
        free = free_budget_eur(new_state)
        markdown, entries, decisions, sources = monthlog.render(
            run_id=run.id,
            round_=r,
            language=run.log_language,
            work=work,
            material=material,
            report=new_report,
            state_before=state,
            story=story,
            messages=messages,
            registry=registry,
            new_sources=caller.new_sources,
            ubs=ubs,
            ubs_file=ubs_file,
            reserve=(held, free),
        )
        log_dir = self.runs_dir / run.id / "log"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"round_{r:02d}.md"
        log_path.write_text(markdown, encoding="utf-8")
        if material.retro:
            (self.runs_dir / run.id / material.retro["file"]).write_text(
                monthlog.render_retro(
                    run_id=run.id,
                    language=run.log_language,
                    retro=material.retro,
                    translated=story.retro,
                ),
                encoding="utf-8",
            )

        cost = sum(m.cost_usd for m in messages)
        self.store.save_round(
            RoundRecord(
                run_id=run.id,
                round=r,
                mode=work.mode,
                mode_reason=work.mode_reason,
                cost_usd=cost,
                input_tokens=sum(
                    m.input_tokens + m.cache_read_tokens + m.cache_write_tokens for m in messages
                ),
                output_tokens=sum(m.output_tokens for m in messages),
                web_search_requests=sum(m.web_search_requests for m in messages),
                notebook=new_notebook.model_dump(),
                reserve_eur=held,
                free_after_reserve_eur=free - held,
                started_at=started,
            )
        )
        self.store.save_state(run.id, r, new_state)
        self.store.save_report(
            RoundReportRecord(run_id=run.id, round=r, report=new_report.model_dump(mode="json"))
        )
        self.store.add_decisions(decisions)
        self.store.add_log_entries(entries)
        self.store.add_sources(sources)
        self._save_decision_log(run, r, work, material, story, ubs, registry, cost, reserves)
        if self.on_round:
            self.on_round(
                RoundSummary(
                    r,
                    work.mode,
                    len(work.final),
                    len(work.rejected) + len(new_report.rejected_decisions),
                    cost,
                    log_path,
                )
            )
        return new_state, new_report, new_notebook
