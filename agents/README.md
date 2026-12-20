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
# manager decided at slack 0 or below. In a terminal it asks there; otherwise answer with
uv run --project agents ubs-agents steer <run_id> godkend --begrundelse "..."
# (--no-escalation on run/resume lets the controller's rejection stand)

# Show which model values UBS's answers change (nothing changes), then make exactly those changes
uv run --project agents ubs-agents apply-answers
uv run --project agents ubs-agents apply-answers --apply

# Compare the web tool versions on one search (or one page with --url); real API calls
uv run --project agents ubs-agents diagnose-web
uv run --project agents ubs-agents diagnose-web --url https://www.petkus.com/

# Build the price catalog once (real API calls); --dry-run shows the worst case first
uv run --project agents ubs-agents build-price-catalog --dry-run
uv run --project agents ubs-agents build-price-catalog --max-usd 6
```

Each round writes `runs/<run_id>/log/round_XX.md`. This is the month log:

- decisions and who proposed them
- rejections
- research tasks: status (found, partial, nothing found, not done), result, search queries and sources
- open questions (at most 8)
- the team's new questions for UBS, with their id and estimate
- disagreements
- sources, and estimates with interval and confidence
- staff, the reserve for estimated prices, and costs

The log language is set with `log_language` (`da` by default) or `--language`.

## Questions for UBS

Real runs share [`data/questions_for_ubs.md`](../data/questions_for_ubs.md). Each question has an id, where it was first asked, the team's estimate meanwhile, the model values it affects, and an empty "Svar fra UBS" field. Every briefing lists them, so the team works with its estimates and uses UBS's answers. Mock runs keep their own copy in `runs/<run_id>/`.

When UBS answers, write the answer after `Svar fra UBS:` and run `ubs-agents apply-answers`. It shows the scenario values the answers change (the summarizer model reads the answers and quotes the words each value comes from). Nothing changes until you run it again with `--apply`. Then the scenario values change, SPEC.md gets a row under "Answers from UBS", and the question moves to "Besvaret". Real runs warn when an answer has not been applied yet.

## Research catalog

Real runs share [`data/research_catalog/`](../data/research_catalog/): one YAML file per fetched datasheet or product page, with the supplier, the products and their figures, the URL and the fetch date. After each research call the summarizer model extracts the pages the agent fetched. The briefing shows the entries for steps that still need equipment; their URLs are valid sources without a new fetch. Mock runs keep their own catalog in `runs/<run_id>/`.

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
- notebook size, and at most 10 plan items and 10 open questions
- prices

Pass your own file with `--config`.

## Storage

- **Default:** JSON files under `runs/<run_id>/db/`, one file per table: runs, rounds, round_reports, messages, decisions, log_entries and sources. Saved states go in `runs/<run_id>/state/`.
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
