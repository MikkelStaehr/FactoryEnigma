# web

Phase 4: the plant in 3D, round by round, and the team's decision log. Next.js (App Router, TypeScript), React Three Fiber and drei, with postprocessing (ambient occlusion, a light tilt-shift). The GUI reads only the JSON files that `ubs-sim export-web` writes; there is no database.

## Run it

From the repo root:

```bash
uv run --project sim ubs-sim export-web <run_id>   # runs/<run_id>/ -> web/public/runs/<run_id>/
pnpm --dir web install
pnpm --dir web dev                                 # http://localhost:3000
```

- `web/public/runs/` is gitignored, because it is derived from `runs/`, which is gitignored too.
- The home page lists the agent team's runs first and the test runs (the mock LLM, scripted plans, the simulator alone) apart under "Testkørsler", each with its kind (the export's `kind`; an older export is a test run unless its id is one the agents give).
- For viewing, a production build loads faster than `pnpm dev`: `pnpm --dir web build && pnpm --dir web start` (see [Rendering](#rendering)).
- Open it on `localhost` or `127.0.0.1`. Next 16 serves its dev resources only to allowed hosts; from any other host the page never hydrates (it stays on the server's first render), and the HMR socket retries every second. To open it from another device, add this machine's address: `UBS_WEB_DEV_ORIGINS=192.168.1.20 pnpm --dir web dev`.
- Export a run again after it has played more rounds.
- `/run/<run_id>?round=4&select=M-PEL-1&view=plot` opens a round with a machine selected, framing the whole plot (leave out `view` for the hall). The address follows the round, the selection and the view.
- `/run/<run_id>/log` is the decision log (see [The decision log](#the-decision-log)). The tabs "3D | Log" at the top left switch between the two views.
- `/run/<run_id>/log?tab=orders` (or `research`, `staff`) opens a register beside the feed (see [The registers](#the-registers)).
- The keys and the mouse:
  - ← and → step between rounds;
  - space plays the rounds;
  - a double-click on a zone (or on a machine in it) zooms into the zone;
  - Esc closes the log, then leaves the zone zoom, then clears the selection.

## Checks

Run these before every commit that touches `web/`:

```bash
pnpm --dir web lint
pnpm --dir web typecheck
pnpm --dir web test        # vitest: layout, flow, camera, events, decision log, timeline, labels, cost, runs
pnpm --dir web build
```

Screenshots of rounds need the installed Chrome and `pnpm dev` running:

```bash
BASE_URL=http://localhost:3000 pnpm --dir web screenshots <run_id> 1,4,10 <out_dir>
BASE_URL=http://localhost:3000 VIEW=plot pnpm --dir web screenshots <run_id> 10 <out_dir>   # the whole plot
BASE_URL=http://localhost:3000 PAGE=log pnpm --dir web screenshots <run_id> 4,10 <out_dir>   # the decision log at a round
BASE_URL=http://localhost:3000 TAB=orders pnpm --dir web screenshots <run_id> 1 <out_dir>      # a register (orders, research, staff)
BASE_URL=http://localhost:3000 TAB=research QUERY="stage=pelleting" FULL=1 pnpm --dir web screenshots <run_id> 1 <out_dir>
```

## The files it reads

`ubs-sim export-web` (`sim/src/ubs_sim/export_web.py`) writes five kinds of file.

`index.json` lists the exported runs, each with its `kind`: `agents` (the real team), `mock` (the mock LLM, which keeps a research catalog in the run directory), `scripted` (`ubs-sim run --save-run`) or `sim` (no round records: the simulator alone).

`<run_id>/manifest.json` holds:
- the calendar (rounds 1–38 with year, month and campaign);
- the campaign windows (8–14, 20–26, 32–38);
- the build windows (1–7, 15–19, 27–31);
- the legacy removal deadline (round 19);
- the plot;
- the run's `kind`;
- every element that stands in the plant in some round, with its size `size_m` (width × depth × height): a machine's from its spec (`size_basis: "spec"`), a display size for legacy lines, utility units and buffers (`"display"`, a buffer's from its capacity; `export_web.py` holds these sizes); a kit's `monitors`;
- `space_warnings`, the export's space check (the simulator has none; see [Layout and camera](#layout-and-camera)).

`<run_id>/round_XX.json` holds:
- `state`: the `FactoryState` after the round, without its lots (`lots` is empty, `lots_count` counts them): the GUI does not read them, and they were 95 % of a late round's file (run 2: 45 MB, now 5.8 MB);
- `report`: the `RoundReport`;
- `log_md`: the month log;
- `record`: the round record's mode and cost, and the controller's reserve and the free budget after it. Rounds saved before the agents recorded these have `null`, shown as "–".
- `derived`: what the simulator's own rules say about the round, namely:
  - each machine's status (from `FactoryState.machine_status`) and whether it is down (a breakdown in the round, or a repair still running at its end);
  - each legacy line's status (running, removing, removed);
  - each building's, buffer's and utility unit's status;
  - the flow order;
  - `campaign_year`: the cost per unit of the campaign year (August to July) the round belongs to, so far (the simulator's campaign result over its rounds up to this one); null before the first campaign year.

`<run_id>/decisions.json` holds the decision log, one entry per round, oldest first: the agents' `db/decision_log.jsonl` as it is (`agents/src/ubs_agents/decision_log.py` defines it). It is written only when the run has one; the manifest's `decision_log_rounds` lists its rounds. A run saved before the log existed gets it with `uv run --project agents ubs-agents backfill-decision-log <run_id>` (no API calls), then a new export.

`<run_id>/registers.json` holds the registers as of the last exported round (`sim/src/ubs_sim/export_registers.py`):
- `orders`: every machine, utility unit, buffer and new building ordered, with its supplier and model, step, line, the rounds it was ordered, is delivered and is ready, its status, its price Figure, and once the price is final (machines on delivery, the rest when ready) the overrun booked and the final price;
- `staff`: every person with the cost of a month, the cost up to the last round and capex or opex; `operators`: the shift crews' wages per round;
- `catalog`: the research catalog's pages, the price catalog (`prices.yaml`: categories, items, whole-plant benchmarks) and the answered UBS questions on prices, each tied to the categories it names. The run's own `research_catalog/` and `questions_for_ubs.md` come first (mock runs keep them), else `data/` (`--catalog`, `--questions`).

The GUI does not compute statuses or rules itself. If a rule is missing from the export, add it to `export_web.py` (or `export_registers.py`).

## The decision log

`/run/<run_id>/log` (`components/log/`, `lib/decisions.ts`) shows the team's decisions as a feed over all rounds, grouped by round, newest first or chronological. The round's heading has its month, mode and cost, and the month log's short summary.

Every agent text in the log is kept as the agent wrote it (English) with the month log's translation (Danish) where there is one. The GUI shows the translation; an untranslated English text is marked `EN`.

The cards, in each round:
- **Look back**, first: the project manager's four points on last round's decisions (expected, happened, the key assumptions confirmed or refuted, the adjustment). From round 2.
- **Campaign retro**, a wider card: what went well, what the team would do differently, what it learned about the plant. After rounds 19, 31 and 38.
- **Decisions:** the type, what it does (in Danish, from the decision's own fields: `whatText`), the price (an estimate or sourced), who proposed it, the step and the machines it is about, and the rationale.
  - Folded: "Alternativer og antagelse" (the options not taken and the key assumption, when the decision has them) and "Detaljer" (the controller's assessment, the steering committee's answer, every number in the decision with its source or estimate, and the simulator's own text).
  - A rejected decision is the same card, quieter (dashed, muted), with who rejected it and why. No red.
- **Disagreements** as a small debate: each party's argument on one line (click to read it all), the winner marked "vandt", the outcome and why.
- **Steering committee:** the order, both reasons, the answer.
- **Research and sources**, folded per round: the research tasks (status, result, queries, sources), the numbers (an estimate with its confidence, or a source link), the sources and the questions for UBS. Long lists show the first 8.

What an item is about: a decision is about the element it names (an order, the machine it orders; a spec or a line, the machines built from it; a removal, the legacy line). A disagreement has no structured references, so it is about the elements its text names.

Filters (kept in the address): type (a kind of card or a decision type), agent, process step and free text (words in any order, in the Danish and the English texts and the ids). `?focus=r04-d5` scrolls to a card and marks it in orange (the only orange in the log); `?round=4` scrolls to a round.

From the log to 3D: a card's title opens the round in 3D with its machine selected; the id chips open that element.

From 3D to the log: the machine card (and the cards of legacy lines, utility units and buffers) has a "Historik" section with every decision, rejection and disagreement about it, oldest first. A row moves the 3D view to its round; "log →" opens the card in the log.

## The registers

Beside the feed, the log has three registers (`components/log/registers/`, `lib/registers.ts`): the tabs "Feed | Bestillinger | Research | Personale" at the top. They read `registers.json` and join it with `decisions.json`.

- **Bestillinger:** one row per order: id, what (its kind and supplier below it, the model on hover), step and line, ordered, expected delivery → ready (with a delay), status in the last round, the estimated price (its interval and confidence below it), the final price and the overrun, the controller's reserve (its share, and the round it was released or "holdes"), and who proposed it (the role on hover). The table fits a laptop screen; narrower, it scrolls sideways inside its own frame. The sums under the table follow the filters: the estimated prices, the capex with the overruns, and the reserve held now, with the capex budget beside them.
  - "Vis afviste" adds the rejected orders, quieter: each order a rejection names, also the orders of a proposal the project manager rejected, except the ones it took from that proposal in the same round.
  - The reserve comes from the decision log's `reserves` (the controller's open reserves after each round). A run whose log has none shows "–".
- **Research:** one row per research task over all rounds: round, task, agent, step (or the step of the order it was for), status, searches, sources, and whether it was used: a decision in its round or later cites one of its sources (URLs compared without scheme, `www.`, trailing slash or fragment). A row folds out to the result, the searches, the source links and the decisions that used it. Below it:
  - the research catalog's pages by supplier (model, step, number of figures, fetched, this run or another), following the search and step filters; a page folds out to its figures;
  - the price catalog: category (in Danish), item, price and unit, interval, confidence, the first source, and the UBS answer that comes first; a box above it lists the answered UBS questions on prices and the categories they name; a row folds out to the basis and all sources;
  - the whole-plant benchmarks (KWS Einbeck).
- **Personale:** one row per person: id, role (and a consultant's specialty), wage class, hired and left, hours per month (consultants), the cost of a month, the cost to date, capex or opex, and the reason for the hire (the hire decision's rationale; the core team is "Kerneteam fra start"). The shift crews are one row (opex). The sums: a month now, to date, capex and opex.

The top bar (3D | Log, the run, the tabs) stands in the same place in every tab, and the 3D | Log switch where it is in the 3D view.

Common to all three:
- A click on a column heading sorts by it (again: the other way); rows without a value go last.
- Filters, the sort and the selected row are kept in the address (`?tab=orders&status=on_order&sort=price&dir=desc&sel=M-PEL-1`), so a view can be shared.
- A click on a row opens its main target: an order that stands in the plant opens in 3D (the last round, selected); a rejected order, a building and a person open their card in the feed; a research task folds out. The row's small link opens the other one ("log →": the card in the feed).
- The selected row is the only orange; the way back from 3D or the feed marks it again (`sel`).
- Ids and numbers are in mono.

## What is drawn, and how

### Layout and camera

The model has no coordinates yet, so `lib/layout.ts` places everything:
- The first building stands in the middle of the plot, and any others in a row beside it. A building is drawn only once it is in the state (ordered): a ghost while it is built, solid when ready. Its zones and their labels appear with it.
- Zones are strips along the building's width, in proportion to their area. They are named in Danish by their kind (Produktionshal, Lager, ...), whatever the name in the data.
- The elements of a zone are packed in rows from the back wall, with an aisle in front of each row, in the order they were ordered (flow order within a round), the long side along the row. An element goes into the first row it fits in.
- Nothing stands outside its zone. When the zone has no room left, what came after it was full stands shrunk in an **overflow row** along the front wall, hatched, behind an aisle, with the caption "Ingen plads · N" below the wall; its card says so. The simulator has no space check: `export-web` warns (`zone Z-WH (2,400 m2, 1,836 m2 usable) is too small from round 13 ...`) when the floor a zone's equipment needs (its footprint with 3 m beside it and a 5 m aisle in front) is more than the zone's usable floor (less 3 m along its walls). The GUI's rows need a little more room than that sum, so its overflow row may start a round or two before the warning.
- Each zone keeps its front-left corner free (15 × 5 m) for its label, so no equipment and no stream covers it; a small room has its label above it. "· for lille" follows the area from the round the export finds the zone too small.
- Small kits, sensors and gateways (under 1.5 m²) are mounted on top of their machine (the machine a kit monitors, or the first process machine of a sensor's line) when it stands in the same zone. Small equipment that is not mounted is drawn at least cabinet size (0.9 × 0.7 × 1.8 m), together at the end of its zone. Equipment on a line that the team put in another zone than the line's machine stays in its own zone; the export warns about it, and its card says so.
- Utility units outside any zone stand in a yard behind the building.
- The layout is computed once from every element of every round, so an element keeps its place over the timeline.

The camera (`lib/camera.ts`, the rig in `components/scene/Scene.tsx`):
- The first view frames the hall: the buildings and everything that stands in the plant in any round of the run (the yard too) fill about 70 % of the part of the screen the panels, the timeline and the view switch above it leave free, centred in it. The frame is the same in every round. The orbit centre stays there too.
- A small switch at the bottom left (Hal / Hele grunden) changes to the whole plot with a little air, and back. Pressing the active one frames it again.
- A double-click on a zone, or on a machine in it, zooms into the zone from the current angle. Esc, or the zone's button next to the switch, goes back to the view before it.
- Switches glide; a resize reframes at once; the user's own orbit is kept otherwise and stops a glide.

### Display-only sizes

Machines use their spec's width, depth and height. Some elements have no dimensions in the model, so they get display sizes, which are not model numbers (the export writes them, `size_m`; `lib/layout.ts` keeps the same tables for older exports):
- legacy lines;
- utility units;
- buffers (sized from their capacity).

Their cards say so, as they do for small equipment drawn at cabinet size and for an element in the overflow row.

### Models

Procedural, clay-like shapes for each kind of equipment (`components/scene/models.tsx`):
- cleaning: sieve decks and a cyclone;
- grinding: a drum;
- steeping: tanks and a dryer;
- pelleting: rotary pans along a dryer tunnel;
- coating: a vessel on legs;
- packing: a hopper and a belt;
- palletizing: a robot cell;
- silos, pallet stores, transformer, boiler, compressor, filter house, lab bench.

### Status

Running equipment, legacy included, is what the eye sees first; ordered equipment is a faint ghost.

| Status | Looks like |
|---|---|
| ordered | ghost: a faint body and a thin, dark outline; casts no shadow |
| in storage | a packed crate on its place |
| installing | half-transparent, with a scaffold frame |
| operational | solid, with moving parts turning |
| waiting for utilities | dimmed, with an unlit lamp |
| down | dark, with a muted red lamp |
| legacy | darker, patinated; it sinks and fades in its removal round |

All statuses ease into each other over about half a second.

### Colour by line

- Machines on a step's first line are warm sand, those on its second line cool slate (`lib/lines.ts`); the line's number is its place in the step's list of lines.
- Legacy lines keep their patina. Shared equipment (utility units, buffers, lab, equipment off the lines) stays neutral.
- Orange is only the bottleneck and the selected element. A legend under the title explains the colours, and the machine card names the line.

### Seed flow

- Small particles in a thin, calm stream between the process machines that ran each step in the round (not the sensors, kits or gateways on the line), one stream per line, in the line's colour.
- The streams run in the free floor (`lib/flow.ts`): out of a machine's front into the aisle in front of its row (an overflow row's back), along the aisles and through the gaps between machines, and into the next machine's front. They are routed on a 1 m grid (A*, a turn costs four cells, so the paths are tidy) around everything standing in the round, ghosts included, 0.9 m clear of it and 1.5 m from the walls, and around the label corners. Corners are rounded. Tests check, also in a crowded warehouse, that no stream runs through equipment or a label corner, and none through a wall.
- Raw seed comes in at a door in the building's left end wall, and pallets leave at a door in the nearer end wall; the streams start and end at the wall, not outside it.
- Storage without a buffer is no point of its own: the stream runs from pelleting straight to coating.
- The density is proportional to the tons from the round report (`tons_in` per step, shared between the lines).
- Steeped lots join pelleting, and the rest bypass steeping.
- The stream into the bottleneck is orange, and its seeds queue up before the step. The bottleneck equipment gets an orange outline.

### Events

The simulator writes each event's detail in English (`sim/src/ubs_sim/engine`). `lib/events.ts` translates it into Danish by the event's kind, reading the numbers out of the English sentence:
- A sentence it does not recognise keeps its English text.
- An unknown kind is shown as it is.
- A test checks that every kind in the simulator's `SimEvent` has a translation, and a sample of each sentence.

If the simulator changes a sentence, change its pattern in `lib/events.ts`.

### The panel

The side panel shows the round's key figures (`components/panel/Panel.tsx`). **Cost per unit** shows the campaign year's figure so far as its main number (`derived.campaign_year`: all costs and depreciation from August to this month over the units sold in that time; at the end of the year it is the campaign's result) and the month's figure below it. A month's figure swings a lot (from 2.67 to 41.95 EUR in run 2), because sales fall in a few months while the costs run every month; the ⓘ explains it and gives the rounds and the units sold. Rounds before the first campaign year have no main number. An export from before 23 December 2026 shows the month's figure alone.

### Rendering

- The pixel ratio starts at 1 and goes up to at most 1.5 when the frame rate allows (drei's `PerformanceMonitor`), back to 1 when it drops: on a laptop's integrated GPU (an Intel Iris Plus 655 here) a pixel ratio of 2 with the post-processing gave 4.7 frames a second.
- The shadow map (2048²) is drawn only for two seconds after a round changes, while the statuses ease in, not every frame.
- Ambient occlusion (N8AO, medium quality) runs at full resolution and is transparency-aware, so it does not darken through ghosts.
- Tilt-shift keeps a sharp band across the middle and softens towards the top and the bottom, in two passes (across, then up and down) with 10 samples each, so thin lines are not doubled or grainy.
- The first round loads first, then its neighbours, then the other rounds one at a time when the browser is idle; a round asked for before then is fetched at once.
- `window.__ubsStats` holds what the last frame drew (draw calls, triangles, shader programs, pixel ratio).
- Measured on 23 December 2026 (run 2, round 26, the machine above, headless Chrome): before, the scene was ready after 22 s at 4.7 frames a second, with 3.3 MB of round files sent (45 MB unpacked) and main-thread blocks of 0.6 and 0.5 s; now, with `pnpm dev`, the first frame after 1.4 s, the main thread free after 1.7 s, 26 frames a second, 0.9 MB sent and 516 draw calls; with a production build, the first frame after 0.7 s and the main thread free after 1 s (674 KB of JavaScript instead of 2 MB).
- Each element has one outline (dark for a ghost, orange when highlighted); transparent bodies do not write depth or cast shadows.

### Style

- The theme is dark: near-black background, warm off-white text.
- Hanken Grotesk for text, IBM Plex Mono only for numbers and small labels.
- There is one orange accent, used for the bottleneck and the selected element.
