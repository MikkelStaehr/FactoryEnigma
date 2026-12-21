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
- Open it on `localhost` or `127.0.0.1`. Next 16 serves its dev resources only to allowed hosts; from any other host the page never hydrates (it stays on the server's first render), and the HMR socket retries every second. To open it from another device, add this machine's address: `UBS_WEB_DEV_ORIGINS=192.168.1.20 pnpm --dir web dev`.
- Export a run again after it has played more rounds.
- `/run/<run_id>?round=4&select=M-PEL-1&view=plot` opens a round with a machine selected, framing the whole plot (leave out `view` for the hall). The address follows the round, the selection and the view.
- `/run/<run_id>/log` is the decision log (see [The decision log](#the-decision-log)). The tabs "3D | Log" at the top left switch between the two views.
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
pnpm --dir web test        # vitest: layout, flow, camera, events, decision log, timeline, labels
pnpm --dir web build
```

Screenshots of rounds need the installed Chrome and `pnpm dev` running:

```bash
BASE_URL=http://localhost:3000 pnpm --dir web screenshots <run_id> 1,4,10 <out_dir>
BASE_URL=http://localhost:3000 VIEW=plot pnpm --dir web screenshots <run_id> 10 <out_dir>   # the whole plot
BASE_URL=http://localhost:3000 PAGE=log pnpm --dir web screenshots <run_id> 4,10 <out_dir>   # the decision log at a round
```

## The files it reads

`ubs-sim export-web` (`sim/src/ubs_sim/export_web.py`) writes four kinds of file.

`index.json` lists the exported runs.

`<run_id>/manifest.json` holds:
- the calendar (rounds 1–38 with year, month and campaign);
- the campaign windows (8–14, 20–26, 32–38);
- the build windows (1–7, 15–19, 27–31);
- the legacy removal deadline (round 19);
- the plot;
- every element that stands in the plant in some round.

`<run_id>/round_XX.json` holds:
- `state`: the `FactoryState` after the round;
- `report`: the `RoundReport`;
- `log_md`: the month log;
- `record`: the round record's mode and cost, and the controller's reserve and the free budget after it. Rounds saved before the agents recorded these have `null`, shown as "–".
- `derived`: what the simulator's own rules say about the round, namely:
  - each machine's status (from `FactoryState.machine_status`) and whether it is down (a breakdown in the round, or a repair still running at its end);
  - each legacy line's status (running, removing, removed);
  - each building's, buffer's and utility unit's status;
  - the flow order.

`<run_id>/decisions.json` holds the decision log, one entry per round, oldest first: the agents' `db/decision_log.jsonl` as it is (`agents/src/ubs_agents/decision_log.py` defines it). It is written only when the run has one; the manifest's `decision_log_rounds` lists its rounds. A run saved before the log existed gets it with `uv run --project agents ubs-agents backfill-decision-log <run_id>` (no API calls), then a new export.

The GUI does not compute statuses or rules itself. If a rule is missing from the export, add it to `export_web.py`.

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

## What is drawn, and how

### Layout and camera

The model has no coordinates yet, so `lib/layout.ts` places everything:
- The first building stands in the middle of the plot, and any others in a row beside it.
- Zones are strips along the building's width, in proportion to their area. They are named in Danish by their kind (Produktionshal, Lager, ...), whatever the name in the data.
- The elements of a zone are packed in rows from the back wall, in flow order, with an aisle in front of each row. Utility units stand in a yard behind the building.
- The layout is computed once from every element of every round, so an element keeps its place over the timeline.

The camera (`lib/camera.ts`, the rig in `components/scene/Scene.tsx`):
- The first view frames the hall: the buildings fill about 70 % of the part of the screen the panels leave free, centred in it. The orbit centre stays there too.
- A small switch at the bottom left (Hal / Hele grunden) changes to the whole plot with a little air, and back. Pressing the active one frames it again.
- A double-click on a zone, or on a machine in it, zooms into the zone from the current angle. Esc, or the zone's button next to the switch, goes back to the view before it.
- Switches glide; a resize reframes at once; the user's own orbit is kept otherwise and stops a glide.

### Display-only sizes

Machines use their spec's width, depth and height. Some elements have no dimensions in the model, so they get display sizes, which are not model numbers:
- legacy lines;
- utility units;
- buffers (sized from their capacity).

Their cards say so.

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

- Small particles in a thin, calm stream between the equipment that ran each step in the round, one stream per line, in the line's colour.
- The streams follow the aisles: out of a machine to the aisle in front of its row, along it, and into the next machine. Between zones they turn down the corridor at the zone border. Corners are rounded. A test checks that no stream runs through other equipment.
- Raw seed arrives at the building's left end wall, and pallets leave at the nearer end wall.
- The density is proportional to the tons from the round report (`tons_in` per step, shared between the lines).
- Steeped lots join pelleting, and the rest bypass steeping.
- The stream into the bottleneck is orange, and its seeds queue up before the step. The bottleneck equipment gets an orange outline.

### Events

The simulator writes each event's detail in English (`sim/src/ubs_sim/engine`). `lib/events.ts` translates it into Danish by the event's kind, reading the numbers out of the English sentence:
- A sentence it does not recognise keeps its English text.
- An unknown kind is shown as it is.
- A test checks that every kind in the simulator's `SimEvent` has a translation, and a sample of each sentence.

If the simulator changes a sentence, change its pattern in `lib/events.ts`.

### Rendering

- Ambient occlusion (N8AO) runs at full resolution and is transparency-aware, so it does not darken through ghosts.
- Tilt-shift keeps a sharp band across the middle and softens towards the top and the bottom, in two passes (across, then up and down) with dense samples, so thin lines are not doubled or grainy.
- Each element has one outline (dark for a ghost, orange when highlighted); transparent bodies do not write depth or cast shadows.

### Style

- The theme is dark: near-black background, warm off-white text.
- Hanken Grotesk for text, IBM Plex Mono only for numbers and small labels.
- There is one orange accent, used for the bottleneck and the selected element.
