# FactoryEnigma (UBS Greenfield Sim)

A team of AI agents (Anthropic API) designs a sugar beet seed plant from scratch inside UBS's existing building and runs it through three campaigns, one monthly round at a time. A Python simulator (`sim/`, package `ubs_sim`) plays each month. The agent team (`agents/`, package `ubs_agents`) researches, proposes, discusses and decides. Phase 4 (`web/`, Next.js + React Three Fiber) shows an exported run in 3D, round by round (MVP).

Read these instead of guessing (this file does not repeat them):
- [SPEC.md](SPEC.md): all game rules; `(locked)` marks rules that change only by agreement.
- [RETRO.md](RETRO.md): what run 1 showed (bugs fixed, team behaviour, cost per round).
- [agents/README.md](agents/README.md): the agent team, the month log, the catalogs, the configuration.
- [data/questions_for_ubs.md](data/questions_for_ubs.md): questions only UBS can answer (in Danish). The user writes the answers there.
- [README.md](README.md): repo layout and the simulator commands.
- [web/README.md](web/README.md): the 3D GUI, the files it reads and how it draws them.

## Commands

Run from the repo root. `sim` and `agents` are separate uv projects; `web` is a pnpm project.

```bash
# Tests and lint (run all four before every commit)
uv run --project sim pytest sim
uv run --project agents pytest agents
uv run --project sim ruff check sim && uv run --project sim ruff format --check sim
uv run --project agents ruff check agents && uv run --project agents ruff format --check agents

# Simulator alone (no API)
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 14 --seed 1
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 20 --runs 5   # Monte Carlo; 20 rounds = campaign 1's whole year
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 38 --seed 1 --decisions data/plans/run1_continued.yaml --save-run runs/plan-run1-continued   # a scripted plan, then export-web plan-run1-continued

# Agent team. --mock: no API calls, no cost.
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 3 --seed 1 --max-usd 20 --mock

# These cost money (real API calls): only after the user says yes, always with --max-usd
uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 1 --seed 1 --max-usd 3
uv run --project agents ubs-agents resume <run_id> --rounds <new total> --max-usd <new total cap>
uv run --project agents ubs-agents diagnose-web --model claude-haiku-5-5 --tool web_search_20250305 --uses 1 --max-usd 0.2
uv run --project agents ubs-agents build-price-catalog --dry-run      # the worst case, no calls
uv run --project agents ubs-agents build-price-catalog --only pelleting,lab --redo --max-usd 3
uv run --project agents ubs-agents apply-answers                      # preview (small LLM call)
uv run --project agents ubs-agents apply-answers --apply              # make exactly the changes shown

# Steering committee: a run waits when the controller rejects an order the project
# manager decided at slack <= 0 (a desktop notification). Ask the user, then answer for them:
uv run --project agents ubs-agents steer <run_id> godkend|afvis --begrundelse "..."
# Without an answer within --steer-timeout minutes (default 60) the controller's rejection
# stands, noted in the month log and the decision log; a later answer is refused.

# Web GUI (phase 4): export a run, then open http://localhost:3000
uv run --project agents ubs-agents backfill-decision-log <run_id>   # only for runs saved before 21-12-2026; no API calls
uv run --project sim ubs-sim export-web <run_id>          # -> web/public/runs/<run_id>/ (gitignored)
pnpm --dir web install && pnpm --dir web dev           # open on localhost (other hosts: see web/README.md)
# Web checks (before every commit that touches web/)
pnpm --dir web lint && pnpm --dir web typecheck && pnpm --dir web test && pnpm --dir web build
BASE_URL=http://localhost:3000 pnpm --dir web screenshots <run_id> 1,4,10 <out_dir>   # needs pnpm dev
BASE_URL=http://localhost:3000 PAGE=log pnpm --dir web screenshots <run_id> 4,10 <out_dir>   # the decision log
BASE_URL=http://localhost:3000 TAB=orders pnpm --dir web screenshots <run_id> 1 <out_dir>      # a register: orders, research, staff
```

- `run` and `resume` take `--no-escalation`: the controller's rejection then stands, and the run never waits. `--steer-timeout MINUTES` sets how long it waits for the steering committee.
- Between rounds a run stops (`budget_exhausted`) when less is left than one round's cap (USD 3.50), so no round is paid for and left unplayed; `resume` with a higher `--max-usd` continues.
- For long runs, start them in the background:
  - prefix the command with `PYTHONUNBUFFERED=1` and send its output to a log;
  - watch the log for `^round `, `^run `, `STYREGRUPPEN` and errors.
- Runs write to `runs/<run_id>/`, which is gitignored: the month logs are `log/round_XX.md` (Danish), the campaign retros `log/retro_campaign_X.md`, the database rows are in `db/*.jsonl` (the structured decision log in `db/decision_log.jsonl`), and the states are in `state/after_round_XX.json`.
- The demo run `m19` (19 mock rounds, no cost) lives outside `runs/`; make it again with `uv run --project agents ubs-agents run data/greenfield_start.yaml --rounds 19 --seed 1 --max-usd 20 --mock --run-id m19 --runs-dir <dir> --no-escalation`, then `uv run --project sim ubs-sim export-web m19 --runs-dir <dir>`.
- `--max-usd` on `resume` is the new total cap for the run, not an addition to what it has spent.
- The round cap is in `agents/src/ubs_agents/config.yaml` (USD 3.50).

## Working rules

- **Language.** Reply to the user in Danish. Code, comments, SPEC.md and other docs are in English. The month logs and `questions_for_ubs.md` are Danish by design.
- **No API calls without the user's yes**, and always with `--max-usd`. Show the estimated price first (e.g. `build-price-catalog --dry-run`, or an estimate from earlier rounds in `runs/*/db/messages.jsonl`).
- **Show a plan before larger changes**, and wait for the user's answer.
- **After every change:** run the tests and ruff for both packages (and the web checks when `web/` changed), then commit, then push to `main`.
  - Before committing, check that `git ls-files .env.local` prints nothing.
  - End commit messages with the attribution line the harness gives.
- **Every number is a `Figure`** with either a `source` (a URL retrieved, `SPEC.md#anchor` for a locked rule, or `SPEC.md#answers-from-ubs` for an answer from UBS) or an `estimate` (a rationale). A known placeholder has `TODO` in its rationale, plus a question for UBS. See SPEC.md#data-provenance.
- **Locked rules** (`(locked)` in SPEC.md) change only by agreement with the user, and in SPEC.md first.
- **`.env.local`** holds `ANTHROPIC_API_KEY`. Never commit it and never print it. The agents load `.env.local`, then `.env`, and never override variables already set.
- **Data assets are kept in git:**
  - `data/research_catalog/*.yaml`: one technical extract per fetched page,
  - `data/research_catalog/prices.yaml`: the price catalog and the whole-plant benchmarks,
  - `data/questions_for_ubs.md`.
  Commit what a run adds to them.
- When the simulator changes, campaign 1 must still calibrate: `sim/tests/test_calibration.py`, 3,300 harvested t ±10 % with legacy lines only, and about 20 % of the harvested mass to pelleting.

## Status (23 December 2026)

- **3D and log review (23 December, no API calls; see web/README.md#what-is-drawn-and-how):**
  - Nothing stands outside its zone any more. What has no room stands shrunk in a hatched overflow row inside the zone ("Ingen plads · N"), and `export-web` prints a space-check warning: the simulator has no space check. Run 2: Z-WH (2,400 m², 1,836 m² usable) is too small from round 13 (159 % in round 38); five edge gateways stand in Z-PROD while their lines are in Z-WH, and two kits stand in Z-WH while their machines are in Z-PROD. The scripted plan: Z-WH from round 12 and Z-LAB too small.
  - The seed flow is routed on a 1 m grid around everything standing (A*), only into process machines, from and to doors in the end walls; small kits and sensors are mounted on their machine; the hall view frames everything in the run (the same in every round, above the timeline and the view switch); a building appears only once ordered; zone labels have a free corner.
  - Loading: the round files leave out the lots (run 2: 45 MB to 5.8 MB), rounds load near ones first then when idle, the pixel ratio adapts (1 to 1.5), shadows are drawn only after a round changes. On this laptop (Intel Iris Plus 655): ready after 22 s at 4.7 fps before; now the first frame after 1.4 s (`pnpm dev`) or 0.7 s (production build) at 26 fps.
  - Log: the top bar stands in the same place in every tab; the orders table folds supplier, delivery and confidence into other columns and scrolls in its own frame; the home page lists test runs (mock, scripted, sim; the export's `kind`) apart. The panel's cost per unit shows the campaign year so far (`derived.campaign_year`) with the month below it.

- **Scripted plan (21 December, no API calls):** [data/plans/run1_continued.yaml](data/plans/run1_continued.yaml) plays run 1's decisions in rounds 1-10 and a plan by hand to round 38: cleaning line 2, packing, palletizing, buffers after every tested step, more extraction and compressed air, and the Industry 4.5 equipment (an MES, an edge gateway and an inline quality sensor per line, a condition-monitoring kit per process machine, samplers after every tested step and at intake, a seed laboratory in its own building B-LAB / Z-LAB whose X-ray and multispectral imager shorten the holds). Seed 1: C1 3,202 t (legacy), C2 6,551 t, C3 6,589 t; cost per unit 20.3 / 18.2 / 19.9 EUR; Industry 4.5 0/7, 7/7, 7/7; 15.18 million EUR committed, 0.73 million of it price overruns. Cleaning is the bottleneck (97-98 % at its peak); pelleting runs at most 46 % with two lines. `ubs-sim run --save-run` writes a scripted run that `export-web` reads, and the campaign summary lists each Industry 4.5 requirement, met or not, and why.
- **Industry 4.5 variants (21 December, seed 1, cost per unit over the whole game):** A without the 4.5 equipment (lab and samplers kept) 18.48 EUR, 14.29 million committed; B with it 18.40, 15.18 million; C with one pelleting line 18.04, 11.56 million (the same tons: one line reaches 89 %); D one pelleting line without 4.5 18.12. In a plant with spare capacity 4.5 saves 0.08 EUR per unit (yield and operator time); with one cleaning line (E/F, tight) it saves 0.62 EUR per unit and 150 t more per campaign, but that plant loses about 2,200 t of raw seed per campaign either way.
- **Retro numbers (22 December):** the campaign retro gets the code's campaign overview (`campaign_overview` in `retro.py`) as its only source of numbers and must quote it; `check_numbers` marks a number more than 10 % from every overview figure it can come from (by unit and by the topic in its clause) as "afviger fra simulatoren" in the retro file, the month log's notes, the decision log and the notebook's lesson. On run 2's retros it marks the 3,450 t and the worked-out 1,650 t, and lets the quoted figures pass.
- **Planning checks (22 December, `planning.py`):** after the order deadlines the briefing lists, as facts with needed-by round, last order round and slack: tested steps whose new equipment starts without a hold buffer, ordered equipment that would start without supply, and Industry 4.5 requirements covered only in part (steps and lines missing).
- **Raw intake (21 December):** the raw intake (today's raw storage and the yard) feeds the first step on new lines too (SPEC.md#raw-material-arrivals). A raw store is optional; in the model it adds only storage cost (the plan without one: the same tons, 129,000 EUR more budget left). `no_buffer` now fires only for a missing hold buffer, not for a direct coupling that waits.
- **Breakdowns (21 December, agreed with the user; SPEC.md#random-events):** a machine's MTBF is its spec's `mtbf_h`, else `default_mtbf_h_by_stage` (cleaning 400 running hours, grinding 250, steeping 500, pelleting 250, coating 300, packing 150, palletizing 1,000; MTTR 4 h; all estimates, Q-034). The rest of its OEE availability (changeovers, cleanouts) slows the line as a fixed factor, so the line keeps the spec's availability. Before, MTBF was MTTR × A ÷ (1 − A): the plan had 296 stops per campaign year and cleaning stood still 17 % of its running time; now about 53 stops and 2 %.
- **Industry 4.5 effects (21 December, agreed with the user; SPEC.md#industry-45-effects):** where a requirement is covered, it changes the plant: inline quality cuts the process loss 10 % (cleaning, grinding; the most uncertain and most valuable, Q-023/Q-024), no manual entry and traceability cut operator cost 3 % and 1 %, predictive maintenance gives MTBF × 1.5, MTTR × 0.75 and maintenance −10 % (a condition-monitoring kit per process machine, `order_machine` with `monitors`, retrofits it), ERP to the line cuts changeovers 25 %, energy per ton cuts energy 3 %, and lab instruments with `rapid_test_steps` shorten those holds by 2 days. All estimates in `sim_params.industry45_effects`; the round report lists what each saved (`industry45_effects`), and the briefing explains them. In a round where nothing runs, requirement 5 is judged on the latest campaign's most frequent bottleneck (`bottleneck_by_round` in the state), so the plan holds 7/7 between campaigns too.

- **Research catalog filled (21 December, outside a run, no API calls):** 30 new pages (85 in all) for every step and area: pre-cleaning, optical sorting, calibration, priming, pelleting and coating (Petkus MultiCoater CM, NoroGard R800), packing, palletizing, silos, sampling, laboratory (X-ray, multispectral) and utilities (transformer, heat pumps, compressor, ATEX filter). Every figure is copied from its page; the notes compare with the legacy lines and mark laboratory and pilot scale. Eight older polishing and priming pages were retagged to `grinding` and `priming`.
  - [data/research_catalog/GAPS.md](data/research_catalog/GAPS.md) lists what is still missing per step, and why: industrial pelleting, steeping/priming and grinding of sugar beet seed have no public data.
  - New questions for UBS: Q-031 (current pelleting and dryer), Q-032 (steeping/priming), Q-033 (grinding): who supplied UBS's equipment and what it can do.
  - **The briefing's choice (fixed 21 December):** within the same cap of 30 entries, steps take turns (round-robin): the bottleneck and steps with no slack left first, then steps without ordered equipment, then the rest; within a step industrial scale and datasheets first; at most 3 models per entry. The section stays about 30,800 characters. A test keeps pelleting and coating in it.

- **Registers in the log view (21 December, see web/README.md#the-registers):** tabs "Feed | Bestillinger | Research | Personale".
  - `export-web` also writes `registers.json` (`sim/src/ubs_sim/export_registers.py`): the orders with dates, status, price, final price and overrun; the staff with monthly cost, cost to date and capex or opex, and the shift crews; the research catalog's pages, the price catalog with the benchmarks, and the UBS answers on prices.
  - The decision log keeps the controller's open reserves per round (`reserves`), live and in backfill.
  - Proposal refs with a note after them (`S-OT/P2 (U-EXT-2)`) are looked up by agent and P-number (`resolve_ref`), and the project manager's prompt asks for the bare ref. Run 1 was backfilled again on 21 December (no API calls): its five project-manager rejections with such refs now have their proposal, and its rows have reserves.

- **Run 3** (`20261222-0858-greenfield_start-s1-add9`, 22 December, seed 1 like run 2): stopped after round 22 with `account_blocked` (the account's own API usage limit in the Claude Console; access again 2027-01-01 00:00 UTC unless raised); USD 23.71 spent, of it about 0.74 on round 23's calls before the block. Resume with `uv run --project agents ubs-agents resume 20261222-0858-greenfield_start-s1-add9 --rounds 38 --max-usd 38 --steer-timeout 60` once the limit allows, and after the user's yes. With the planning checks and the retro overview: all five hold buffers ordered in r12-13 and ready r16, before the new lines (no `no_buffer` event); both pelleting lines ordered in r7; an instrumentation package on every line, an MES and condition-monitoring kits (r14-15), so Industry 4.5 reached 6/7 from r21 (machine data missing on M-PACK-1). By round 22: C1 22.87 EUR per unit (run 2 26.05, plan B 20.32), C2 pelleted 3,905 t in r20-22 (run 2 1,606, plan B 4,088), committed 13.15 million EUR. Its campaign 1 retro quoted the overview; the one number marked (859 t) was a false mark by the check (a unit inside a key name), fixed on 22 December.
- **Run 2** (`20261221-1402-greenfield_start-s1-ca78`, 21 December): all 38 rounds for USD 31.16 (30 full rounds at 1.01, 8 light at 0.10), no errors, no steering committee, 5 project-manager rejections, none by the simulator. C1 3,202 t (legacy), 26.05 EUR per unit (the new coating line had no hold buffer from round 19, so the year sold less); C2 5,691 t, 18.15 EUR, 800 t of raw seed written off at round 32 because coating blocked the plant in rounds 20-23; C3 6,589 t, 20.20 EUR; Industry 4.5 0/7, 2/7, 2/7 (ERP and energy; no sensors or gateways on cleaning and grinding); 13.50 million EUR committed. Over the game 19.25 EUR per unit (the scripted plan 18.40). The team added 4 questions for UBS (Q-036 to Q-039) and 22 catalog pages (107 entries). Exported to the web.
  - **Lessons from run 2:**
    - A tested step's new line needs a buffer for the germination hold ready when it starts. Coating had none from r19: it blocked, the whole plant stood still in r22-23, and 800 t of C2's seed were written off. The briefing's planning checks now show this (with slack 3 in round 13 of run 2).
    - The team ordered cautiously: pelleting line 1 in r6 (run 1: r4), line 2 in r19, the last possible round; many rounds were research only (r16-18, r21, r23, r25).
    - Industry 4.5 needs equipment on every line of every step: an MES covers only requirement 6, lab instruments do not cover steps, and the integrator pelleting spec gave no machine data (requirement 1).
    - The retros' numbers were unreliable (C2's said 3,450 t lost; the simulator had 800 t). The retro now quotes the code's campaign overview and its numbers are checked (22 December).
    - Measured cost: USD 1.01 per full round, 0.10 per light round; the PM chose light rounds from r28, when nothing was due.
- **Run 1** (`20261219-2121-greenfield_start-s1-2390`) is a learning run (v1), stopped after round 10 at a cost of USD 24.61. See RETRO.md. Do not resume it. The next run: see [Next step](#next-step). Its decision log was backfilled on 21 December (`db/decision_log.jsonl`, no API calls); it has no alternatives, key assumptions, look backs or retros, and its disagreements and the controller's approvals are in English.
- **Built 21 December** (agents, not yet tried against the API; see agents/README.md):
  - **Decision log:** a structured row per round (`decision_log` table, `decision_log.py`) with every agent text as written and its Danish translation; `backfill-decision-log` builds it for older runs; `export-web` writes it to `decisions.json`.
  - **Alternatives and key assumption** on each of the project manager's decisions, and from round 2 a **look back** on last round's decisions (four points, top of the month log), both in the existing decision call.
  - **Campaign retro** after rounds 19, 31 and 38 (one extra project-manager call; at most 10 points; `log/retro_campaign_X.md`). Its "learned" and "do differently" points become the notebook's **lessons** (at most 10, older ones compressed; not counted against the plan items).
  - The summarizer now also translates each disagreement per party and the controller's assessments. The month log's output cap is 16,000 tokens (it was cut off at 8,000 in rounds 6 and 9 of run 1).
  - **Estimated extra cost:** USD 0.01–0.02 per round (Sonnet output in the decision call; the translations on Haiku cost under USD 0.001), plus USD 0.05–0.10 in each retro round; about USD 0.6–1.0 over a 38-round game. Not measured yet.
- **Built since run 1** (not yet tried against the API):
  - **Lot quality:** a germination and a waste share per raw batch; machine specs may give their mass yield, sorted-out seed, waste removal and germination effect.
  - **Optional steps:** `pre_cleaning`, `optical_sorting` and `priming`, added with `add_process_step` at a chosen place (`after`). Optical sorting can stand after grinding or after cleaning. An added step stands before the germination test of the step it follows.
  - **The germination check at every test:** a lot below the sales minimum is stopped at the first test where it falls below. Its raw seed was bought already; the materials it carries are written off. The report and the briefing show where in the flow lots were stopped.
  - **Materials:** a lot carries the materials of the steps it went through, per ton of mass into the step (pelleting 327 EUR per t of seed, coating 61 and packing 15 per t of pellets). They are booked as opex (`materials`) in the round it is sold, or as a write-off when it is stopped; never both. About 0.74 EUR per unit through all three steps.
  - **Yield** (SPEC.md#lot-quality):
    - The raw material caps the yield at 27 % of the harvested mass (`inherent_yield_by_stage`: cleaning 49 %, grinding 55 %). This inherent loss is not booked.
    - On top, each step loses good seed (process loss): legacy 18 % and 10 %, which gives UBS's 20 % to pelleting (oral, unconfirmed); new lines 5 % and 3 % (24.8 %) unless a machine gives `seed_reject_share`.
    - `Lot.intake_raw_t` holds the harvested tons: the campaign measure, legacy capacity, energy and maintenance count them. `raw_t` falls with process loss.
  - **Raw material purchases** (SPEC.md#raw-material-purchases):
    - Raw seed is booked as opex (`raw_material`) at its genetic line's price × harvested tons when a lot enters processing, or at the end of its campaign window if it never does.
    - The line prices were drawn once around 3,000 EUR/t (sd 20 %, scaled to that mean): 1,870 to 4,470 EUR. All are estimates (Q-022).
    - Lost seed (process loss, stopped lots, seed not pelleted in time) is no longer written off at 1,000,000 DKK/t: it gives no units.
    - Legacy scenario, campaign 1 (20 rounds, seeds 0–4): cost per unit 27.52 ± 0.37 EUR (was 5.41), of which raw material about 23 EUR; 149 units per harvested ton; 3,245 t pelleted. `test_yield_and_purchases.py` checks it.
  - **Recorded from UBS:** the answers to Q-002, Q-026, Q-027 and the sales figure Q-028 (see [Open points](#open-points)).
  - **Savings:**
    - the research catalog appears only in research calls;
    - calls without web tools are not cached;
    - research calls may write 24,000 output tokens;
    - small model slips are fixed by the code instead of a retry;
    - research runs on medium effort where the catalog covers the task's step.
    The estimate is about USD 1.75 per full round (down from 2.70). It has not been measured yet.
- **Built during run 1:**
  - the research catalog and the price catalog;
  - order deadlines and known facts in the briefing;
  - research in the project manager's priority order, with ordered equipment first;
  - a reserve per stage;
  - the controller's review on Sonnet, without judging sources;
  - escalation to the steering committee;
  - price overruns at delivery.
- **Models:** Sonnet by default. Haiku for the summarizer, the controller's research, and the project manager's triage and research plan. See `config.yaml`.
- **Phase 4 MVP (`web/`, see web/README.md):**
  - `ubs-sim export-web <run_id>` writes each round as JSON: the state, the report, the month log, the round record, and the statuses the simulator's rules derive. It does not change a state.
  - The GUI shows:
    - the site, building and zones, with machines auto-placed in their zone;
    - a procedural model per kind of equipment, coloured by line (sand / slate; legacy patina, shared equipment neutral);
    - status as look: ordered (ghost), in storage (crate), installing (scaffold), operational, waiting for utilities, down, and legacy until removed;
    - a timeline over rounds 1–38 with campaigns, build windows (rounds 1–7, 15–19, 27–31) and the legacy deadline (round 19);
    - the seed flow as a thin stream per line along the aisles, its density proportional to the tons per step, with the bottleneck in orange;
    - a side panel with the round's key figures, the month log, and a card per machine (spec, price, status, supplier, and the source or estimate of each number);
    - the simulator's events in Danish (translated in `web/lib/events.ts` by kind; an unknown kind or sentence stays as it is);
    - a camera that opens on the hall (about 70 % of the free screen), a switch to the whole plot, and a double-click zoom into a zone (Esc goes back).
  - The agents now save the controller's reserve and the free budget after it in each round record (`reserve_eur`, `free_after_reserve_eur`); export-web reads them from there. Run 1 has none, so the GUI shows "–".
  - **The decision log** (`/run/<run_id>/log`, tabs "3D | Log"): a feed of cards per round (newest first or chronological) with the look back, the campaign retro, decisions (alternatives and assumption folded), rejected decisions (dimmed), disagreements as a small debate, the steering committee, and research and sources folded per round; filters for type, agent, process step and free text. The machine card in 3D has a "Historik" section; a card in the log opens its round in 3D with the machine selected.
- **Tests at the last commit:** sim 212 passed; agents 175 passed, 1 skipped (it needs a database); web 81 passed.

## Open points

- **UBS questions** ([data/questions_for_ubs.md](data/questions_for_ubs.md)):
  - **Answered:**
    - Q-001: the raw material value, 1,000,000 DKK/t (locked, SPEC.md#raw-material-value).
    - From Mikkel on 2026-12-20:
      - Q-002: the 3,300 t is raw material at intake, including sticks, stones, foreign seed and multigerm.
      - Q-026: the germination tests run in parallel while the lot stands still (`hold_days` now has a source).
      - Q-027: the purchase price depends on the genetics.
      - Q-028 (a control figure): UBS sold 1,885,000 units last year, across fodder beet, multigerm, chicory and conventional monogerm. The model gives about 0.5 million units from 3,300 t (149 per t); if the 3,300 t covers all products, sales are about 570 units per t, and the yield or the pellet weight is wrong. Noted in SPEC.md#calibration; not recalibrated until Q-029 and Q-030 are answered.
  - **Open, needed before the next run:**
    - **Q-022:** what 1,000,000 DKK/t covers (harvested raw material or usable seed, cost price or sales value), and the purchase price per harvested ton per genetic line (or a typical interval).
      - The purchase price drives most of cost per unit (about 23 of 27.5 EUR).
      - The working hypothesis (a sales value of usable seed) is in SPEC.md#raw-material-value. The locked value itself is unchanged until the user says yes.
    - **Q-023 and Q-024:** the yield cap (27 %), how the loss splits into inherent loss and process loss, and how it splits over cleaning, calibration and grinding. Today's 20 % is oral and unconfirmed.
    - **Q-025:** whether sorted-out material has a sales value (none in the model now).
    - **Q-029:** which products the 3,300 t of raw material at intake covers.
    - **Q-030:** how many of the 1,885,000 units sold last year were conventional monogerm.
  - **Open, also important:**
    - Q-031 to Q-033: who supplied UBS's current pelleting (with dryer), steeping and grinding equipment, and what it can do (no public data for these steps).
    - Q-018 and Q-019: germination at intake and the sales minimum (80 %). A stopped lot now costs only its units and materials, no longer EUR 3 million.
    - Q-021: the material costs (about 0.74 EUR per unit).
    - Q-034: unplanned stops and repair hours per line last campaign, and the changeover time between lots (the MTBF defaults).
    - Q-035: how much raw seed the intake holds today (a limit would make a raw store worth buying).
  - **The other open questions** (Q-003 to Q-017, Q-020) stay estimates in the model until answered.
- **Space in the model:** the simulator has no space check (a zone can hold more equipment than fits, and line equipment can stand in another zone than its line). `export-web` warns about both; a rule in the simulator would be a change to SPEC.md, by agreement.
- **Phase 4:** the MVP is built. Not yet done:
  - coordinates in the model (the GUI lays the plant out itself);
  - dimensions for legacy lines, utility units and buffers (display sizes now, written by `export-web`).

## Next step

A **new run in January, once UBS has answered Q-022 to Q-025, Q-029 and Q-030.** Until then, no run.

1. The user writes the answers in `data/questions_for_ubs.md`.
2. Preview them with `apply-answers`. It makes a small LLM call, so ask the user first. Then run it with `--apply`.
3. If Q-022 changes what 1,000,000 DKK/t means, change SPEC.md#raw-material-value first, with the user's agreement: it is locked.
4. Run the tests and ruff for both packages. The calibration and the legacy cost per unit in `test_yield_and_purchases.py` may need new numbers, also to match the sales figure (Q-028). Then commit and push.
5. Show the run's estimated price: run 2 measured USD 31.16 for 38 rounds (30 full rounds at 1.01, 8 light at 0.10); the round cap is USD 3.50. Start the run only after the user's yes, with `--max-usd` and `--steer-timeout`.
6. The steering committee waits at most `--steer-timeout` minutes (default 60, built 21 December); then the controller's rejection stands and the logs say so.
