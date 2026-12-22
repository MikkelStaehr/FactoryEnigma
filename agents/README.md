# agents

The AI agent team (phase 3). Each employed staff member is an agent that researches, proposes and debates. The project manager decides, and the controller approves everything that costs money. Their decisions drive the simulator in `sim/` one round (month) at a time.

The rules are in [SPEC.md](../SPEC.md#agent-team).

## Run

Run these commands from the repo root.

```bash
# Mock LLM: no API calls, no cost
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 3 --seed 1 --max-usd 20 --mock

# Real run on the Anthropic API (needs ANTHROPIC_API_KEY, or `ant auth login`)
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 1 --seed 1 --max-usd 3

# Continue a run that stopped on its budget (with a new total cap), or after the API
# refused the account (status account_blocked) once the account works again
uv run --project agents ubs-agents resume <run_id> --max-usd 10

# The steering committee: a run asks when the controller rejects an order the project
# manager decided at slack 0 or below, with a desktop notification. Answer in its terminal,
# or with
uv run --project agents ubs-agents steer <run_id> godkend --begrundelse "..."
# Without an answer within --steer-timeout minutes (default 60, config
# steering_timeout_minutes) the controller's rejection stands and the logs say so.
# (--no-escalation on run/resume lets the controller's rejection stand at once)

# Show which model values UBS's answers change (nothing changes), then make exactly those changes
uv run --project agents ubs-agents apply-answers
uv run --project agents ubs-agents apply-answers --apply

# Compare the web tool versions on one search (or one page with --url); real API calls
uv run --project agents ubs-agents diagnose-web
uv run --project agents ubs-agents diagnose-web --url https://www.petkus.com/

# The structured decision log of a run saved before it existed (no API calls), for the
# web GUI's log view; --force builds it again
uv run --project agents ubs-agents backfill-decision-log <run_id>

# Build the price catalog once (real API calls); --dry-run shows the worst case first
uv run --project agents ubs-agents build-price-catalog --dry-run
uv run --project agents ubs-agents build-price-catalog --max-usd 6
```

Each round writes `runs/<run_id>/log/round_XX.md`. This is the month log:

- at the top, from round 2: the project manager's look back on last round's decisions (what was expected, what happened, which key assumptions held, what is adjusted)
- decisions, who proposed them, and the controller's assessment
- each decision's alternatives (not taken, with why) and key assumption (and what would change the decision)
- rejections
- research tasks: status (found, partial, nothing found, not done), result, search queries and sources
- open questions (at most 8)
- the team's new questions for UBS, with their id and estimate
- disagreements
- sources, and estimates with interval and confidence
- staff, the reserve for estimated prices, and costs
- in rounds 19, 31 and 38: a pointer to the campaign retro, `runs/<run_id>/log/retro_campaign_X.md` (what went well, what the team would do differently, what it learned about the plant; at most 10 points)

The log language is set with `log_language` (`da` by default) or `--language`. The summarizer translates the agents' texts in one call (output cap `log_max_tokens`, 16,000).

### The decision log

Each round also saves a structured row in the `decision_log` table (`decision_log.py`): the decisions with their payload, rationale, controller assessment, price Figure, alternatives and key assumption; the rejections with who rejected them and why; the steering committee's cases; the disagreements (topic, each party's position, outcome, winner, why); the research tasks with their sources; the estimates and the sourced numbers; the questions for UBS; the look back and the retro; and the controller's open reserves at the end of the round (`reserves`: each order at an estimated price whose price is not final yet, with its price, confidence, share and reserve; they add up to the round record's `reserve_eur`). Every agent text is kept as written (`original`) with its translation (`translated`, null where there is none). `ubs-sim export-web` copies the rows to `decisions.json` for the web GUI's log view.

`backfill-decision-log` builds the rows for a run saved before the table existed, from the rows it saved (the decisions, the agents' answers in `messages`, the sources and the round records); the reserves come from the saved states and the run's `estimate_reserve`. A test checks that a backfill of a mock run gives exactly the rows the run saved. Run 1 has no alternatives, key assumptions, look backs or retros (they did not exist), and its disagreements and the controller's approvals are in English.

### Proposal refs

A proposal is named by its agent and number, `S-OT/P2` (a second proposal with the same number gets a `'`). The project manager's prompt, the decision task and the schemas ask for the ref exactly so, with nothing after it. Models still add a note now and then (`S-OT/P2 (U-EXT-2)`), so `resolve_ref` (`stages.py`) matches a ref on its agent and P-number, and the decision, the rejection and the discussion save the proposal's own key. The month log and `backfill-decision-log` look refs up the same way (run 1 saved five rejections with a note after the ref).

### Planning checks in the briefing

After the order deadlines, `planning.py` adds facts computed from the state, each with when the item is needed, the last order round and the slack: tested steps whose new equipment starts without a buffer for the germination hold, ordered equipment that would start without supply, and Industry 4.5 requirements the ordered equipment covers only in part (the steps and lines not covered). In run 2 it would have shown the missing coating hold buffer in round 13, with 3 rounds of slack.

### Industry 4.5 in the briefing

The state summary has a section "Industry 4.5 effects" (`industry45_text` in `briefing.py`): what each requirement does to the plant where it is covered (SPEC.md#industry-45-effects), with the scenario's estimates, and where it is covered now (steps, monitored machines, ERP, the lab's rapid-test steps). It says in capitals that the inline-quality yield effect is the most uncertain and the most valuable one. The month report adds what each effect saved last round. The automation/OT engineer's prompt points at the condition-monitoring kit (`order_machine` with `monitors`) and at `rapid_test_steps`.

### The campaign retro and the lessons

After the round in which a campaign's result is final (19, 31 and 38: the round before the next campaign's raw seed arrives, and the game's last round), the project manager writes the retro in one extra call (`retro.py`). It gets each round's key figures since the previous retro, the decisions and their key assumptions, the disagreements and the notebook, not the full briefing. The code keeps at most 10 points (taking the three lists in turn). "Learned" and "do differently" go into the notebook's lessons, a fixed section the briefing shows to every agent: at most 10 lessons, not counted against the plan items; when a retro adds new ones past the cap, the summarizer compresses the older ones in the notebook call (else the oldest drop). In retro rounds every stage leaves `retro_reserve_usd` (0.15) more of the round's budget.

The retro gets the code's campaign overview (`campaign_overview` in `retro.py`: pelleted, arrived and lost raw seed, seed not pelleted yet, sold, cost per unit, budget, overruns, downtime and blocked hours per step, bottlenecks, Industry 4.5, each round, and the earlier campaigns) as its only source of numbers, and the task says to quote them, not estimate. `check_numbers` reads every number in the retro (with its unit; round and campaign references, ids, rates and small counts left out) and compares it with the overview figures it can come from: those of its topic when words such as "written off", "pelleted", "sold" or "blocked" stand in its clause, else all of its unit. One more than 10 % off is marked "afviger fra simulatoren" in the retro file, the month log's notes, the decision log (`retro.flags`, shown in the web log) and the notebook's lesson. The check is a guard, not a proof: a worked-out number close to another figure of the same topic can pass.

## Questions for UBS

Real runs share [`data/questions_for_ubs.md`](../data/questions_for_ubs.md). Each question has an id, where it was first asked, the team's estimate meanwhile, the model values it affects, and an empty "Svar fra UBS" field. Every briefing lists them, so the team works with its estimates and uses UBS's answers. Mock runs keep their own copy in `runs/<run_id>/`.

When UBS answers, write the answer after `Svar fra UBS:` and run `ubs-agents apply-answers`. It shows the scenario values the answers change (the summarizer model reads the answers and quotes the words each value comes from). Nothing changes until you run it again with `--apply`. Then the scenario values change, SPEC.md gets a row under "Answers from UBS", and the question moves to "Besvaret". Real runs warn when an answer has not been applied yet.

## Research catalog

Real runs share [`data/research_catalog/`](../data/research_catalog/): one YAML file per fetched datasheet or product page, with the supplier, the products and their figures, the URL and the fetch date. After each research call the summarizer model extracts the pages the agent fetched. The briefing shows at most `catalog_briefing_entries` of them, taken from each step in turn (`briefing_selection` in `research_catalog.py`): last round's bottleneck and steps with no slack left first, then steps without ordered equipment, then the rest; within a step industrial scale and datasheets first, at most 3 models per entry. Their URLs are valid sources without a new fetch. Mock runs keep their own catalog in `runs/<run_id>/`.

## Price catalog

`data/research_catalog/prices.yaml` holds a price basis per equipment category: cleaning and calibration, grinding, steeping, pelleting incl. drying, coating, packing, palletizing, silos and buffers, utilities, the seed laboratory and a hall per m². `ubs-agents build-price-catalog` researches it once, one call per category, from contract values in EU tenders (TED), used-machine prices and published investments in seed plants. Each item has a value, an interval, a confidence, its basis and its sources. A category already in the file is kept unless `--redo` is given; `--only` picks categories.

The briefing shows the catalog, with prices UBS has answered above it. The team prices from it and researches technical data only.

## Configuration

`src/ubs_agents/config.yaml` holds:

- models per role and per role and stage (`claude-sonnet-5-5` by default; `claude-haiku-5-5` for summaries, the research catalog, the controller, and the project manager's triage and research plan)
- effort per stage, and per role and stage (`effort.roles`)
- USD caps per round (USD 3.50 per round) and the reserves each stage leaves for the next
- web tools: the tool versions (`web_search_20250305` and `web_fetch_20250910`, chosen with `diagnose-web`), a cap on fetched content, and searches and fetches per agent call (6 and 6)
- supplier websites for seed processing (`suppliers`), shown in every briefing so agents can fetch them directly
- the controller's reserve for estimated prices (`estimate_reserve`: high 5 %, medium 15 %, low 30 %)
- the price catalog build (`price_catalog`: model, effort, web quota per category)
- research the catalog covers (`effort.covered_research`, `limits.catalog_covered_entries`, `covered_web_searches`, `covered_web_fetches`) and the output cap of research calls (`proposals_max_tokens`)
- discussion length
- notebook size, and at most 10 plan items, 10 open questions and 10 lessons
- the campaign retro (`effort.retro`, `limits.retro_reserve_usd`, `limits.retro_max_points`) and the month log's output cap (`limits.log_max_tokens`)
- prices

Pass your own file with `--config`.

## Storage

- **Default:** JSON files under `runs/<run_id>/db/`, one file per table: runs, rounds, round_reports, messages, decisions, decision_log, log_entries and sources. Saved states go in `runs/<run_id>/state/`.
- A message keeps the raw web tool blocks of its call under `content.web` (searches, fetches and their results, with long texts cut) and the failures under `content.web_errors`, with error codes. Failures are also noted in the month log.
- **Postgres (Supabase):** set `SUPABASE_DB_URL` to the connection string and run `uv run --project agents ubs-agents db init` once. After that, every run uses the database.

## Layout

| Module | Contents |
|---|---|
| `orchestrator.py` | The run loop: team work, simulation, log, notebook, budget and account stops, and resume |
| `stages.py` | Triage, research plan, proposals, discussion, decision and the controller's review |
| `estimates.py` | Estimate checks and the reserve for estimated prices |
| `research_catalog.py` | The research catalog: entries, extraction and the briefing section |
| `price_catalog.py` | The price catalog: categories, `build-price-catalog` and the briefing section |
| `ubs_questions.py`, `scenario_values.py`, `answers.py` | The questions file, scenario values by path, and `apply-answers` |
| `calls.py` | One agent call: budget check, call, cost, sources, validation and one retry |
| `diagnose.py` | `diagnose-web`: one search or fetch on each web tool version, side by side |
| `llm/` | Anthropic client (Messages API with web search and fetch), mock LLM, prices |
| `briefing.py`, `notebook.py`, `monthlog.py`, `sources.py`, `roles.py`, `prompts/` | Briefing, notebook, month log, source registry, roles and system prompts |
| `decision_log.py` | The structured decision log: the row, its assembly from the month log's material, and `backfill-decision-log` |
| `retro.py` | The campaign retro: its rounds, its input, the call and the cap |
| `store/` | JSON and Postgres stores, `schema.sql` |

## Tests

```bash
uv run --project agents pytest agents
```

The whole loop is tested on the mock LLM:

- validation and retry of decisions
- invented sources
- controller approval
- budget stops and resume
- that roles which are not employed take no part
- that the log has every section
- the decision log (live and backfilled), the look back, alternatives and key assumptions, the campaign retro in round 19 and the notebook's lessons
