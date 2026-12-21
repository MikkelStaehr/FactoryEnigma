# Research catalog

Technical extracts of every datasheet and product page the agent team has fetched, shared across rounds and runs (SPEC.md#research-catalog).

One YAML file per page:

- `supplier`, and `products`: each with `model`, `kind`, `stages` (the process steps or areas it serves) and `figures` (`name`, `value`, `unit`, `note`), copied from the page
- `notes`: scale (laboratory, pilot, industrial), ATEX, what the page does not give
- `url`, `title`, `fetched` (date), and where it came from: `run_id`, `round`, `agent_id`

The summarizer model writes an entry right after the agent's call that fetched the page. The briefing shows at most 30 entries, taken from each step in turn, the most pressing steps first (bottleneck or no slack left, then steps without ordered equipment, then the rest); within a step industrial scale and datasheets come first (SPEC.md#research-catalog). Their URLs are valid sources without a new fetch.

An extract cut off at the output limit is not saved, so the page can be fetched again.

Entries can be corrected by hand: keep the format, and the next run uses the corrected numbers.

Entries can also be added by hand, from pages fetched outside a run: they have `run_id: manual-<date>`, `round: 0` and the author as `agent_id` (`claude-code` for the round on 21 December 2026, which added 30 pages for every step and area). Write them through `ResearchCatalog.save` so the id and the format match. [GAPS.md](GAPS.md) lists what the catalog still lacks per step and why, with the questions for UBS that would close it.

## prices.yaml

The price catalog (SPEC.md#price-catalog): a price basis per equipment category, built once with `ubs-agents build-price-catalog`. Each category has priced items with `item`, `unit`, `value`, `interval`, `confidence`, `basis` and `sources` (each `url` and what it `gives`). The team prices its decisions from it; a price UBS has answered comes first. It can be corrected by hand too.

`whole_plant_benchmarks` (kept by hand) lists what whole seed plants cost, each with `value`, `unit`, `period`, what it `covers`, a `note` on how far it compares, and `sources`. The briefing shows them so the team can compare its total budget.
