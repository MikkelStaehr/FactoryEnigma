# UBS Greenfield Sim

A simulation in which a team of AI agents designs a sugar beet seed factory from scratch and runs it through three campaigns.

The game rules are in [SPEC.md](SPEC.md).

## Layout

| Path | Contents | Phase |
|---|---|---|
| [`sim/`](sim/) | Python 3.12 package `ubs_sim`: factory twin (Pydantic v2) and simulator (SimPy, `ubs_sim.engine`) | 1 (twin), 2 (simulator) |
| [`data/`](data/) | Scenario files (YAML) | 1 |
| [`agents/`](agents/) | AI agent team on the Anthropic API (own uv project) | 3 |
| [`web/`](web/) | Next.js + React Three Fiber: the plant in 3D, round by round ([web/README.md](web/README.md)) | 4 |
| [`SPEC.md`](SPEC.md) | All game rules | 1 |

## Development

The project uses [uv](https://docs.astral.sh/uv/). Run these commands from the repo root:

```bash
uv sync --project sim                    # install Python 3.12 + dependencies
uv run --project sim pytest sim          # tests
uv run --project sim ruff check sim      # lint
uv run --project sim ruff format sim     # format
```

To run the simulator (phase 2):

```bash
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 14            # one run, a table per round
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 38 --runs 10  # Monte Carlo
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 14 --decisions plan.yaml --json reports.json
```

A decisions file maps rounds to actions (see [SPEC.md](SPEC.md#decisions)):

```yaml
8:
  - {action: schedule_removal, stage: cleaning_calibration, removal_round: 15}
  - {action: set_intake_cutoff, campaign: 1, days_before_end: 30}
```

`--save-run runs/<run_id>` writes the run as the agents do (states and round reports), so `ubs-sim export-web <run_id>` shows a scripted plan in the web GUI. [data/plans/run1_continued.yaml](data/plans/run1_continued.yaml) is such a plan: run 1's decisions in rounds 1-10, then a plan by hand that finishes the plant (a free test, no API calls; its header has the commands).

To run the agent team (phase 3, see [agents/README.md](agents/README.md)):

```bash
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 3 --seed 1 --max-usd 20 --mock  # no API calls
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 1 --seed 1 --max-usd 3          # real run
uv run --project agents ubs-agents apply-answers  # UBS's answers in data/questions_for_ubs.md -> model values
uv run --project agents pytest agents
```

To see a run in 3D (phase 4, see [web/README.md](web/README.md)):

```bash
uv run --project sim ubs-sim export-web <run_id>   # runs/<run_id>/ -> web/public/runs/<run_id>/
pnpm --dir web install && pnpm --dir web dev       # http://localhost:3000
```

To load a scenario:

```python
from ubs_sim import FactoryState

state = FactoryState.load("data/greenfield_start.yaml")
print(state.ledger.capex_budget.remaining_eur)
print(state.open_estimates())  # placeholders still marked TODO

from ubs_sim.engine import simulate_round

next_state, report = simulate_round(state, decisions=[], seed=1)
print(report.model_dump_json(indent=2))
```
