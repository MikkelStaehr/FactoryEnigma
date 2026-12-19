# UBS Greenfield Sim

A simulation in which a team of AI agents designs a sugar beet seed factory from scratch and runs it through three campaigns.

The game rules are in [SPEC.md](SPEC.md).

## Layout

| Path | Contents | Phase |
|---|---|---|
| [`sim/`](sim/) | Python 3.12 package `ubs_sim`: factory twin (Pydantic v2) and simulator (SimPy) | 1 (twin), 2 (simulator) |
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

To load a scenario:

```python
from ubs_sim import FactoryState

state = FactoryState.load("data/greenfield_start.yaml")
print(state.ledger.capex_budget.remaining_eur)
print(state.open_estimates())  # placeholders still marked TODO
```
