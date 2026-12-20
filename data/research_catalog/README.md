# Research catalog

Technical extracts of every datasheet and product page the agent team has fetched, shared across rounds and runs (SPEC.md#research-catalog).

One YAML file per page:

- `supplier`, and `products`: each with `model`, `kind`, `stages` (the process steps or areas it serves) and `figures` (`name`, `value`, `unit`, `note`), copied from the page
- `notes`: scale (laboratory, pilot, industrial), ATEX, what the page does not give
- `url`, `title`, `fetched` (date), and where it came from: `run_id`, `round`, `agent_id`

The summarizer model writes an entry right after the agent's call that fetched the page. The briefing shows the entries for steps that still need equipment, and their URLs are valid sources without a new fetch.

An extract cut off at the output limit is not saved, so the page can be fetched again.

Entries can be corrected by hand: keep the format, and the next run uses the corrected numbers.

## prices.yaml

The price catalog (SPEC.md#price-catalog): a price basis per equipment category, built once with `ubs-agents build-price-catalog`. Each category has priced items with `item`, `unit`, `value`, `interval`, `confidence`, `basis` and `sources` (each `url` and what it `gives`). The team prices its decisions from it; a price UBS has answered comes first. It can be corrected by hand too.
