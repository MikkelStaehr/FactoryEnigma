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

# Continue a run that stopped on its budget, with a new total cap
uv run --project agents ubs-agents resume <run_id> --max-usd 10
```

Each round writes `runs/<run_id>/log/round_XX.md`. This is the month log:

- decisions and who proposed them
- rejections
- research tasks and their results
- open questions (at most 8)
- questions for UBS
- disagreements
- sources and estimates
- staff and costs

The log language is set with `log_language` (`da` by default) or `--language`.

Questions for UBS from real runs are added to the repo's running [`questions_for_ubs.md`](../questions_for_ubs.md). Mock runs keep their own copy in `runs/<run_id>/`.

## Configuration

`src/ubs_agents/config.yaml` holds:

- models per role (`claude-sonnet-5-5` by default, `claude-haiku-5-5` for summaries)
- effort per stage
- USD caps per round
- web searches per agent
- discussion length
- notebook size
- prices

Pass your own file with `--config`.

## Storage

- **Default:** JSON files under `runs/<run_id>/db/`, one file per table: runs, rounds, round_reports, messages, decisions, log_entries and sources. Saved states go in `runs/<run_id>/state/`.
- **Postgres (Supabase):** set `SUPABASE_DB_URL` to the connection string and run `uv run --project agents ubs-agents db init` once. After that, every run uses the database.

## Layout

| Module | Contents |
|---|---|
| `orchestrator.py` | The run loop: team work, simulation, log, notebook, budget stop and resume |
| `stages.py` | Triage, proposals, discussion, decision and the controller's review |
| `calls.py` | One agent call: budget check, call, cost, sources, validation and one retry |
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
