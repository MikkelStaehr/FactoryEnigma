# UBS Greenfield Sim

A simulation in which a team of AI agents designs a sugar beet seed factory from scratch and runs it through three campaigns.

The game rules are in [SPEC.md](SPEC.md).

## Layout

| Path | Contents | Phase |
|---|---|---|
| [`sim/`](sim/) | Python 3.12 package `ubs_sim`: factory twin (Pydantic v2) and simulator (SimPy, `ubs_sim.engine`) | 1 (twin), 2 (simulator) |
| [`data/`](data/) | Scenario files (YAML) | 1 |
| [`agents/`](agents/) | AI agent team | 3 |
| [`web/`](web/) | Next.js + React Three Fiber front end | 4 |
| [`SPEC.md`](SPEC.md) | All game rules | 1 |

## Development

The project uses [uv](https://docs.astral.sh/uv/). Run these commands from the repo root:

```bash
uv sync --project sim                    # install Python 3.12 + dependencies
uv run --project sim pytest              # tests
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
