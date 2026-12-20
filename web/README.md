# web

Phase 4: the plant in 3D, round by round. Next.js (App Router, TypeScript), React Three Fiber and drei, with postprocessing (ambient occlusion, a light tilt-shift). The GUI reads only the JSON files that `ubs-sim export-web` writes; there is no database.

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
- `/run/<run_id>?round=4&select=M-PEL-1` opens a round with a machine selected.
- The keys:
  - ← and → step between rounds;
  - space plays the rounds;
  - Esc closes the log or clears the selection.

## Checks

Run these before every commit that touches `web/`:

```bash
pnpm --dir web lint
pnpm --dir web typecheck
pnpm --dir web test        # vitest: layout, flow, timeline, month log
pnpm --dir web build
```

Screenshots of rounds need the installed Chrome and `pnpm dev` running:

```bash
BASE_URL=http://localhost:3000 pnpm --dir web screenshots <run_id> 1,4,10 <out_dir>
```

## The files it reads

`ubs-sim export-web` (`sim/src/ubs_sim/export_web.py`) writes three kinds of file.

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

The GUI does not compute statuses or rules itself. If a rule is missing from the export, add it to `export_web.py`.

## What is drawn, and how

### Layout and camera

The model has no coordinates yet, so `lib/layout.ts` places everything:
- The first building stands in the middle of the plot, and any others in a row beside it.
- Zones are strips along the building's width, in proportion to their area. They are named in Danish by their kind (Produktionshal, Lager, ...), whatever the name in the data.
- The elements of a zone are packed in rows from the back wall, in flow order, with an aisle in front of each row. Utility units stand in a yard behind the building.
- The layout is computed once from every element of every round, so an element keeps its place over the timeline.

The first view, and every resize, frames the whole plot with a little air, centred in the part of the screen the panels leave free; the orbit centre stays there too.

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

### Rendering

- Ambient occlusion (N8AO) runs at full resolution and is transparency-aware, so it does not darken through ghosts.
- Tilt-shift keeps a sharp band across the middle and softens towards the top and the bottom, in two passes (across, then up and down) with dense samples, so thin lines are not doubled or grainy.
- Each element has one outline (dark for a ghost, orange when highlighted); transparent bodies do not write depth or cast shadows.

### Style

- The theme is dark: near-black background, warm off-white text.
- Hanken Grotesk for text, IBM Plex Mono only for numbers and small labels.
- There is one orange accent, used for the bottleneck and the selected element.
