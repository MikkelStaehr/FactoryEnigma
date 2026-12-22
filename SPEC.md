# UBS Greenfield Sim: Specification

This document holds the game rules. Rules marked **(locked)** are fixed by the game design: agents and scenarios may not change them. Unresolved questions are collected under [Open points (TODO)](#open-points-todo).

The factory twin in `sim/src/ubs_sim/` implements these rules, and the simulator lives in `sim/src/ubs_sim/engine/`. Locked numbers are in `rules.py`, and each one points back to the section of this document that defines it (for example `SPEC.md#campaign`). Simulation parameters are in the scenario's `sim_params` block, and all of them are estimates.

## Overview

A team of AI agents designs a sugar beet seed factory from scratch (greenfield) inside the existing building, then runs it through three campaigns. The game is played in monthly rounds. In each round the agents make decisions (order machines, hire staff, schedule removal of old equipment, and so on), and the simulator advances the factory by one month.

## Product

- Conventional sugar beet seed, sold as coated pellets.
- **Hard quality requirement (locked):** the finished, packed pellet must fit the farmer's seed drill. Calibration to the correct seed size spectrum is therefore a hard requirement, not an optimisation target.
- All processed seed is sold. There is no demand constraint.

## Process flow

Raw seed arrives from France and Italy, lightly pre-cleaned at origin, in batches of **1–35 t** (locked). The flow is (locked):

| # | Stage (`FlowStage`) | What happens | Modelled as |
|---|---|---|---|
| 1 | `raw_receipt` | Raw seed arrives | Buffer/storage |
| 2 | `cleaning_calibration` | Cleaning and calibration into size fractions | Process step, ≤ 2 lines |
| 3 | `grinding` | Grinding (abrasion of the seed) | Process step, ≤ 2 lines |
| 4 | `steeping` | Only when needed: maturity or fungus | Process step, ≤ 2 lines, optional per lot |
| 5 | `pelleting` | Pelleting, including drying | Process step, ≤ 2 lines |
| 6 | `storage` | Storage of pelleted seed | Buffer/storage |
| 7 | `coating` | Coating, to order | Process step, ≤ 2 lines |
| 8 | `packing` | Packing | Process step, ≤ 2 lines |
| 9 | `palletizing` | Palletizing | Process step, ≤ 2 lines |
| 10 | `shipping` | Dispatch | Buffer/storage |

**Steps the team can add.** Three optional steps can be added to the flow with `add_process_step`, which takes the step's place (`after`: the step it follows) among its allowed places:

| Step (`FlowStage`) | Allowed places | What it is for |
|---|---|---|
| `pre_cleaning` | after `raw_receipt` (before cleaning) | removing coarse waste before cleaning |
| `optical_sorting` | after `grinding` (the default) or after `cleaning_calibration` | sorting out dead, broken or off-colour seed |
| `priming` | after `steeping`, for all lots | priming for faster, more even germination |

- An added step stands directly after its place, **before that step's germination test**: the lot is tested after the added step instead. Optical sorting after cleaning therefore sorts before the first germination test. Priming takes the steeping test only for lots that were steeped.
- A step has one place at a time. To move it, remove it and add it again.
- An added step is a process step like the others, with at most 2 lines. It has no legacy line.
- It is part of the flow from the round one of its lines runs. Until then lots bypass it.
- `remove_process_step` takes an added step out of the flow again, as long as no machine stands on its lines. The locked steps (the table above) cannot be removed.
- What an added step does to a lot comes from its machines (see [Lot quality](#lot-quality)). A step without figures keeps the lot's mass and quality as they are.

## Lot quality

Each lot has a **germination** (%) and a **waste share** (impurities, chaff and dust as a share of its mass).

- **At intake.** Each raw batch gets a germination and a waste share drawn around the means in `sim_params` (`raw_germination_pct` with `raw_germination_sd_pct`, and `raw_waste_share` with `raw_waste_sd`). All four are estimates (TODO: ask UBS, Q-018 and Q-020). The draw has its own random stream, so the arrivals are the same as without quality.
- **Yield.** Only part of the harvested raw material becomes seed for pelleting. UBS (orally, not confirmed, 2026-12-20): today's plant turns about **20 %** of the year's harvest into pellets, partly because some of it is multigerm. The loss has two parts:
  - **Inherent loss**, set by the raw material: sticks, stones, dirt, foreign seed, multigerm, off-size seed and the husk. No machine can do better, so it caps the yield. `inherent_yield_by_stage` gives the most of the mass a step keeps: `cleaning_calibration` 49 %, `grinding` 55 %, so the cap is **27 %** of the harvested mass. Inherent loss is expected: the lot's mass falls, nothing is lost and nothing is booked.
  - **Process loss**: good seed lost to imprecise sorting and calibration or broken in grinding. It depends on the equipment. Each step loses a share of the lot's good seed: today's plant 18 % in cleaning and calibration and 10 % in grinding (`legacy_seed_loss_by_stage`), which gives 20 % to pelleting; new lines 5 % and 3 % (`seed_loss_by_stage`), about 25 %, unless their machines give a `seed_reject_share`.

  A step with an inherent yield keeps `inherent yield × (1 − process loss)` of the mass. The lot's `raw_t` (its raw material, in harvested-ton equivalents) falls by the process loss; its `intake_raw_t` (the harvested tons it arrived with) never changes. All yield figures are estimates (TODO: ask UBS, Q-023 and Q-024).
- **What a machine does.** A machine spec may give four Figures, from its datasheet:
  - `mass_yield`: output mass per input mass,
  - `seed_reject_share`: the share of the good seed it loses or sorts out (process loss),
  - `waste_removal_share`: the share of the lot's waste it removes,
  - `germination_effect_pts`: the change in germination, in percentage points.
- **What a line does.** It combines its process machines' figures: the mass yields multiply, the shares combine (1 − the product of what each keeps), and the germination effects add up. A line without figures keeps the step's defaults: the step's mass yield (`mass_yield`), the step's waste removal (`waste_removal_by_stage`: pre-cleaning half, cleaning all), no process loss and no effect on germination. In `cleaning_calibration` and `grinding` the raw material sets the mass yield, so a machine's `mass_yield` does not apply there, and the process loss is the line's `seed_reject_share` or else the default for new lines. A legacy line keeps the step's defaults with today's process loss.
- **Lost seed is not booked again.** Raw seed is booked at its purchase price when it is bought (see [Raw material purchases](#raw-material-purchases)). Seed lost later (process loss, stopped lots, seed not pelleted in time) gives no units: that is its cost. The report says what the lost seed was bought for (`purchase_eur`), so the team can see what a loss costs. Waste is not raw material, so removing it costs nothing.
- **The germination check.** Every germination test measures the lot's germination and checks it against `min_sales_germination_pct` (estimate 80 %; TODO: ask UBS, Q-019). A lot below it is stopped at the first test where it falls below, and is not processed further. A lot that reaches dispatch without a test is checked there. Lots without a measured germination (the opening stock) pass.
- **Materials.** Each step a lot goes through adds `materials_eur_per_t` for that step × the mass that went into it (estimates; TODO: ask UBS, Q-021): pelleting material 327 EUR per t of seed, seed treatment at coating 61 and packaging 15 EUR per t of pellets. A unit that went through all three carries about 0.74 EUR. The lot carries them until it leaves the plant, and they are booked once: as opex (`materials`) in the round the lot is sold, or as a write-off when it is stopped. A lot still in the plant has booked none. Energy, staff and maintenance are booked as opex when the work happens, so they are not counted here.
- **What a stopped lot costs.** Its raw seed was booked when it was bought and gives no units. The materials it carries are written off; they are not booked as materials opex, so they are not counted twice.
- **The campaign measure.** Harvested tons (`intake_raw_t`) are counted when a lot finishes pelleting. A lot stopped before pelleting does not count. With the defaults, campaign 1 gives on average 3,252 t over seeds 1–5 (3,292 t without a sales minimum). The stopped lots are early in the campaign, so the legacy pelleting line has less work early and cannot make the hours up at the end; seed not pelleted in time is lost as before.
- **Where lots were stopped.** The round report's quality section has, per step after which lots were stopped, the lots, the raw tons and what they cost and gave nothing for (their raw seed's purchase plus their materials), besides the germination of what was sold and of the lots in the plant, the waste share, the process loss per step, and the yield to pelleting (seed mass into pelleting ÷ the harvested tons it came from) next to the cap. The briefing shows the stops of all rounds so far by step, so the team can judge whether a step that raises germination earlier in the flow pays, and a section on yield: the cap, today's and new lines' yields, the mass per harvested ton after each step, and the price of each genetic line with its raw material per unit sold today and at the cap.

## Germination tests

- **(locked)** Four germination tests between process steps: 2 × 7 days and 2 × 14 days.
- **(locked)** A lot stands still until all its tests are complete.
- **The four tests run in parallel, and the lot stands still meanwhile**, so a lot is held for **14 days** per transition. Source: UBS (Mikkel, 2026-12-20; see [Answers from UBS](#answers-from-ubs)).
- **Estimate, pending confirmation from LAB:** tests are done after `cleaning_calibration`, `grinding`, `steeping` (when applied), `pelleting` and `coating`. There are no tests after `packing` or `palletizing`.
- A lot on hold occupies buffer capacity, so holds must be designed into the buffer layout.
- The hold time is a parameter on each hold (`GerminationHold.hold_days`, 14 days). Investments such as faster tests or germination prediction may reduce it later. Nothing reduces it yet.
- Every test measures the lot's germination. A lot below the sales minimum is stopped at the first test where it falls below (see [Lot quality](#lot-quality)).

## Campaign

- **(locked)** Campaign window: 1 August to the end of February, which is 7 rounds.
- **(locked) Today's plant (baseline):**
  - 3,300 t per campaign.
  - 2 lines in cleaning and 2 lines in pelleting.
  - 4 shift crews in the first 3 months of the campaign, then 3.
- **(locked) Target:** 6,600 t per campaign in the same window.
- **Tons per campaign** is the harvested raw tons (`intake_raw_t`) of the lots that finish pelleting inside the campaign window. UBS's 3,300 t is raw material at intake, including sticks, stones, foreign seed and multigerm (UBS, Mikkel, 2026-12-20; see [Answers from UBS](#answers-from-ubs)), so the measure counts a lot's tons as they arrived, whatever was lost on the way. This measure is used for both the score and the [calibration](#calibration).
- Coating, packing and the steps after them run all year (see [Year-round operations](#year-round-operations)).

## Lines and coupling

- **(locked)** At most **2 lines per process step**.
- The team decides how steps are coupled: buffers, direct transfer, shared conveying and so on.

## Year-round operations

- **(locked)** Coating and packing run all year. Coating is done to order.
- All processed seed is sold.

## Raw material value

**(locked)** One ton of raw seed is worth **1,000,000 DKK** (≈ **134,048 EUR** at the locked rate of 7.46 DKK per EUR).

Source: "UBS, bekræftet af Mikkel 2026-12-19".

- **Use:** none in the booking, while Q-022 asks what the value covers. Lost seed is no longer written off at it: raw seed is booked at its purchase price instead (see [Raw material purchases](#raw-material-purchases)). With today's 20 % yield, writing off process loss at 1,000,000 DKK per harvested ton would cost about EUR 115 million a year.
- **Working hypothesis (not locked; TODO: ask UBS, Q-022):** the value is the sales value of a ton of usable (polished) seed, not the purchase price of harvested raw seed. A ton of polished seed becomes about 3 t of pellets, about 750 units, so about 1,333 DKK per unit.
- **In the model:** `RULES.raw_material_dkk_per_t` is a Figure with source `SPEC.md#raw-material-value`. The EUR value is derived with the locked exchange rate.

## Raw material purchases

Raw seed is bought per harvested ton, and its price depends on the genetics (UBS, Mikkel, 2026-12-20; see [Answers from UBS](#answers-from-ubs)).

- **Price per genetic line.** `raw_purchase_eur_per_t_by_line` gives each genetic line a price per harvested ton. The scenario's prices were drawn once at the scenario's start around the mean `raw_purchase_eur_per_t` (3,000 EUR) with a spread `raw_purchase_sd_share` (20 % of the mean): each line's factor is drawn from a normal distribution, fixed per line, cut at 0.5 and 1.5, and the factors are scaled so the lines average the mean. A line without a price gets one drawn the same way. All are estimates (TODO: ask UBS, Q-022):

  | Line | GL-06 | GL-03 | GL-01 | GL-05 | GL-04 | GL-07 | GL-08 | GL-02 |
  |---|---|---|---|---|---|---|---|---|
  | EUR per harvested t | 4,470 | 3,750 | 3,190 | 2,940 | 2,660 | 2,580 | 2,540 | 1,870 |

- **Why 3,000 EUR.** If 1,000,000 DKK/t is the sales value of a ton of usable seed, a harvested ton gives about 26,700 EUR of seed at today's 20 % yield: 3,000 EUR is 11 % of that, a modest share when breeding, processing, treatment and sales carry most of a seed company's costs. To a grower who harvests about 2 t of raw seed per ha, it is about 6,000 EUR per ha. **Why a spread of 20 %:** the price follows the parent line's seed yield per ha (the grower must earn about the same per ha whatever line they grow), which differs by roughly a fifth between lines.
- **When it is booked.** As opex (`raw_material`) when the lot enters its first process step, at its line's price × its harvested tons (`Lot.purchase_eur`). Raw seed that never enters processing in its campaign is booked at the end of the campaign window (the last round, February): it was bought. The event `raw_unprocessed` says so. The opening stock was bought before the game and books nothing.
- **Lost seed.** Process loss, stopped lots and seed not pelleted in time are not booked again: they give no units. A lost harvested ton wastes its line's price, so losses in the dearest lines cost most.

## Greenfield and budget

- **(locked)** The factory is rebuilt in the existing building, where factory and warehouse share one roof. All existing equipment is removed (see [Legacy equipment](#legacy-equipment) for the transition).
- **(locked)** The whole plot may be used for new buildings (for example a delivery warehouse). Building permits are assumed granted.
- **(locked)** Heat, power, compressed air and dust extraction are built new and paid from the budget.
- **(locked)** Budget: **EUR 30 million** for investment. It may never be exceeded.

The ledger keeps capex and opex apart:

| | Paid from the EUR 30 million? | In cost per unit? | Contents |
|---|---|---|---|
| `capex_budget` | Yes | Through depreciation | Machines, construction, utilities, project roles' wages, consultants |
| `opex` | No | Yes | Operations staff's wages (maintenance manager, shift supervisors, operators), energy, maintenance, storage, materials (pelleting material, seed treatment, packaging), raw material |
| Depreciation | No (non-cash) | Yes | Straight-line, from capex entries with a useful life |

**Budget check (locked):** committed capex must never exceed the budget. Committed capex is the sum of:

- booked capex,
- the price of ordered assets that are not booked yet,
- the project wages of everyone currently employed, from the current round to round 38.

Hiring therefore commits a person's wages to the end of the game, and firing releases them. An order or hire is rejected unless the budget still covers the team's wages. That way, the automatic monthly wage postings can never take the budget over the limit.

## Legacy equipment

The old equipment may run **campaign 1** as a black box, with today's capacity (3,300 harvested t per campaign) and today's staffing. Its capacity, energy and maintenance are per harvested ton. It gets about 20 % of the harvested mass to pelleting: the cap of 27 % less today's process loss (see [Lot quality](#lot-quality)).

- There is one `LegacyLine` per process step. It has the zone it stands in, a capacity, operators per shift and a `removal_round`.
- The team decides when each step's legacy line is removed and replaced. A legacy line produces in rounds before its `removal_round`. It is removed during the removal round itself. `null` means removal is not scheduled yet.
- A step cannot produce with legacy and new equipment at the same time. Any new machine on that step must become operational in or after the removal round.
- Where a new machine for the step is placed decides when it can be installed:

  | Placement | Installation and commissioning |
  |---|---|
  | Same zone as the step's legacy line | Can start only after the removal round, so `install_start_round` must be `removal_round + 1` or later. The machine may be delivered earlier and wait in storage. |
  | Elsewhere, e.g. a new area or building | May run in parallel with the legacy line. The machine still cannot produce before the removal round. |

  The model works at zone level. A legacy line's footprint is the zone it stands in.
- A new machine cannot be ordered for a step until that step's removal round is scheduled.
- All legacy numbers are **estimates**.

**Removal deadline (locked).** Every legacy line, on every process step (coating, packing and palletizing included), must be removed by **round 19 (July, year 2)**. Campaigns 2 and 3 therefore run without legacy equipment.

- `removal_round` can be at most 19. A decision that sets it later is rejected.
- If a step's `removal_round` is still not set in round 19, the line is removed in round 19 automatically. The round report gets a `forced_legacy_removal` event for that step.
- From round 20 on, every legacy line has a removal round.
- **Why:** greenfield means that all equipment is replaced. Keeping legacy equipment longer belongs to the brownfield scenario, which comes later.
- **Consequence:** running the game without decisions pellets about 0 t in campaigns 2 and 3, and their raw seed is written off. That is intended: it shows the price of not building.

How the simulator runs the black box:

- **Rate.** A legacy line runs one lot at a time at a fixed net rate in raw-seed tons per working hour. The rate is `capacity_t_per_campaign` ÷ the working hours of a full campaign (campaign steps) or of a full campaign year (year-round steps), counted on campaign 1's calendar. Breakdowns, OEE and sickness are already part of the net rate, so no random events hit legacy lines.
- **Storage.** While a step runs on legacy, its output goes to today's storage, which is unlimited. Raw seed is the same while cleaning runs on legacy. After the step is removed, that storage only empties; no new lots go into it.
- **Staffing and costs.** Staffing is `operators_per_shift` × the shift crews. Energy and maintenance are charged per raw ton (`legacy_energy_kwh_per_t`, `legacy_maintenance_eur_per_t`). Both figures cover the whole plant and are split evenly over the seven steps.
- **Calibration.** The capacity of the campaign steps is calibrated (see [Calibration](#calibration)).

## Machines

- **(locked)** A machine can run only after its **lead time + 2 months** of setup and stress test (commissioning).
- Each machine moves through these steps:

  | Step | Round | Status from that round |
  |---|---|---|
  | Order | `ordered_round` | `on_order` |
  | Delivery | `ordered_round + ceil(lead time) + delay_rounds` | `in_storage` (until installation starts) |
  | Installation starts | `install_start_round`. The default is the delivery round, and it must be the delivery round or later. | `commissioning` |
  | Commissioned | `install_start_round + ceil(commissioning)` | `operational`, or `waiting_for_utilities` while utility capacity is short |

- Commissioning counts from the installation start, not from delivery.
- A machine waiting between delivery and installation is in storage. For now it takes no space in the simulation (see [Open points](#open-points-todo)).
- `install_start_round` can only be set once the machine is ordered.
- Utility units have no separate installation start: they are installed on delivery and commissioned from there.
- A machine spec (catalog entry) holds:
  - model and manufacturer
  - capacity (t/h)
  - power (kW), heat (kW), compressed air (Nm³/h) and extraction (m³/h)
  - ATEX rating
  - footprint and height
  - price, lead time and commissioning time
  - maintenance cost per year, useful life and OEE assumptions
  - optional MTBF and MTTR
  - whether it is a critical machine
  - which Industry 4.5 requirements it contributes to
  - for a lab instrument, optionally the tested steps whose samples it screens fast (`rapid_test_steps`, see [Industry 4.5 effects](#industry-45-effects))
  - optionally what it does to a lot: mass yield, sorted-out seed, waste removed and the effect on germination (see [Lot quality](#lot-quality))

  Each number carries its own provenance.
- **Line rate.** A line runs when all its process machines are operational. Its rate is the lowest, among its process machines, of nominal capacity × OEE performance × OEE quality × the rest of the OEE availability.
  - A machine's OEE availability A (or `default_availability` when the spec has no OEE) is its whole availability: breakdowns, and changeovers and cleanouts between lots.
  - Breakdowns take MTBF ÷ (MTBF + MTTR) of it at random (see [Random events](#random-events)). The rest, A ÷ (MTBF ÷ (MTBF + MTTR)) and at most 1, slows the line as a fixed factor.
  - So the line keeps the availability its spec gives, and only the breakdown part comes as random stops.
- **Placement rules:**
  - A machine's ATEX rating must cover the zone it stands in.
  - A machine must fit under the building's clear height.
  - Lab instruments stand in an analysis lab zone.
  - Nothing can be installed in a new building before it is ready (ordered round + construction time).
- **Utilities.** Missing utility capacity never blocks an order. A machine is installed and commissioned as normal. Once commissioned, it only goes into operation in a round where the utility capacity it needs (power, heat, compressed air, extraction) is ready and free. Until then its status is `waiting_for_utilities`, and the round report has a `waiting_for_utilities` event for it every round it waits.
  - Capacity goes to machines in the order they finished commissioning (then by id). A machine gets it only if every utility it needs still has enough left.
  - Demand is the sum of rated demand, with no diversity factor.

## Quality and analysis

- **(locked)** An analysis room (CT, spectral analysis and so on) must be designed in. It is modelled as a zone of kind `analysis_lab`, with `lab_instrument` machines.
- **(locked)** Continuous sampling with sample division must be designed in. It is modelled with `sampling` machines.
- Inline sensors are optional. They are modelled as `inline_sensor` machines.

## Industry 4.5

Industry 4.5 consists of seven measurable requirements **(locked)**. The score counts how many are met.

| # | Id (`I45Requirement`) | Requirement | Measured as |
|---|---|---|---|
| 1 | `machine_data` | 100 % of critical machines deliver data automatically | Critical machines with automatic data ÷ all critical machines = 100 % |
| 2 | `no_manual_entry` | No manual registrations in production | Number of manual registration points in the production flow = 0 |
| 3 | `lot_traceability` | Full lot traceability without manual work | Every lot's origin, steps, lines, buffers, tests and shipment can be traced from system data alone |
| 4 | `inline_quality` | Inline quality measurement on key parameters | Every key parameter is measured inline at the steps where it is set |
| 5 | `predictive_maintenance` | Predictive maintenance on bottleneck machines | Every machine on the bottleneck step(s) has condition monitoring and a predictive model |
| 6 | `erp_to_line` | ERP to line without manual entry | Production orders reach the lines from ERP with no manual entry |
| 7 | `energy_per_ton` | Energy measured per ton | Energy is metered per step/line and reported as kWh per ton |

Machines list the requirements they contribute to (`MachineSpec.industry45`).

### Industry 4.5 evaluation

The simulator evaluates the requirements every round from what operational machines contribute. The rule is an **estimate** until confirmed. A step "runs" in a round when it has equipment and scheduled working time.

| Requirement | Met when |
|---|---|
| 2, 3, 4, 7 | No running step uses legacy equipment, and every running step has at least one operational machine on its lines that contributes. |
| 1 | No running step uses legacy equipment, there is at least one operational critical machine, and all of them contribute. |
| 5 | The round's bottleneck runs on new equipment, and all its process machines contribute: by their spec, or by an operational condition-monitoring kit that monitors them (see below). In a round without a bottleneck (nothing runs, for example between campaigns), the requirement is judged on the most frequent bottleneck of the latest campaign window played so far (a tie goes to the latest), else on the last known bottleneck; with none yet, it is not met. The state keeps each round's bottleneck (`bottleneck_by_round`) for this. |
| 6 | No running step uses legacy equipment, and at least one operational machine or system contributes (for example an MES modelled as a machine of category `other`). |

**Condition-monitoring kit (retrofit).** A process machine bought without predictive maintenance can get it later. The kit is a machine like any other (vibration and temperature sensors on drives and bearings, edge analytics, a predictive model): it is ordered with `order_machine` and `monitors` set to the process machine's id, its spec lists `predictive_maintenance`, and it has a price, lead time and commissioning as other equipment. Once operational, it covers the machine it monitors.

### Industry 4.5 effects

Industry 4.5 changes how the plant runs, not only its score. Each effect applies where its requirement is covered in the round, so a partial investment pays in part. A step is covered when an operational machine on one of its running lines contributes, as in the evaluation; legacy lines are never covered. All numbers are estimates in `sim_params.industry45_effects`.

| Requirement | Where | Effect (estimate) |
|---|---|---|
| 1 `machine_data` | - | No effect of its own: the others build on it. |
| 2 `no_manual_entry` | per step | The step's operator cost falls 3 % [1-6 %]: no lot labels, weights or batch records written by hand. |
| 3 `lot_traceability` | per step | The step's operator cost falls 1 % [0-3 %]: no searching for lots and papers. |
| 4 `inline_quality` | per step | The step's process loss falls 10 % [0-20 %; low confidence; Q-023, Q-024]: the line is tuned on measured size, purity and moisture. It matters at cleaning and grinding, where the process loss is. **The most uncertain and the most valuable effect:** raw seed is about three quarters of cost per unit, so each tenth of a percentage point of yield counts. |
| 5 `predictive_maintenance` | per process machine: its spec, or a kit that monitors it | MTBF × 1.5 [1.2-2], MTTR × 0.75 [0.5-1], maintenance cost −10 % [0-25 %]. Changeovers are unchanged, so the machine's availability rises by what breakdowns no longer take. |
| 6 `erp_to_line` | all new lines, while an operational machine or system contributes | Changeovers and cleanouts between lots (the rest of the availability, see [Machines](#machines)) take 25 % less time [10-40 %]: orders, recipes and settings reach the line without manual entry. |
| 7 `energy_per_ton` | per step | The step's energy falls 3 % [1-6 %]: metered energy is managed. |

**The laboratory's rapid tests** (not one of the seven requirements). A germination hold after a step lasts 2 days less [0-4] when an operational lab instrument lists the step in its spec's `rapid_test_steps`. X-ray (empty and damaged seed) and multispectral imaging (viability) screen a lot's sample within hours, so a lot that screens clean is released before the 14-day test ends. The list is the instrument's capacity: the steps whose samples it can screen. The test still runs, and a lot below the sales minimum is still stopped at its release.

The round report lists each effect applied, where, and what it saved: operator cost, energy and maintenance in EUR, good seed kept in t (with its raw price), and the lots released early.

## Time

- **(locked)** 1 round = 1 month. Round 1 = January of year 1, and round 38 = February of year 4, so there are **38 rounds** in total.
- Round `r` is month `((r - 1) mod 12) + 1` of year `floor((r - 1) / 12) + 1`.
- **(locked)** There are three campaigns:

  | Campaign | Months | Rounds |
  |---|---|---|
  | 1 | Aug year 1 – Feb year 2 | 8–14 |
  | 2 | Aug year 2 – Feb year 3 | 20–26 |
  | 3 | Aug year 3 – Feb year 4 | 32–38 |

- A scenario's `start_date` sets the calendar year of round 1 and must be 1 January.

## Simulation

### Rounds

`simulate_round(state, decisions, seed) -> (new_state, RoundReport)` simulates `state.current_round` and does not change the state it is given. A round runs in this order:

1. If this round is the first in which the campaign's raw seed arrives, everything from earlier campaigns that has not finished pelleting is written off (see [Raw material arrivals](#raw-material-arrivals)).
2. Random delivery delays are drawn for machines due this round.
3. The decisions are applied in order (see [Decisions](#decisions)). Rejected decisions are reported with a reason.
4. In round 19, every legacy line still without a removal round is removed (`forced_legacy_removal`, see [Legacy equipment](#legacy-equipment)).
5. Depreciation starts for assets that entered service. A machine enters service when it first becomes operational.
6. Every machine waiting for utilities is reported.
7. The month is simulated in SimPy, with hours as the time unit.
8. In round 38, after the month, all seed that has not finished pelleting is written off (`end_of_game_write_off`, see [Raw material arrivals](#raw-material-arrivals)).
9. Opex (including any write-off) and project wages are posted, and the Industry 4.5 status is evaluated.
10. `current_round` moves on. After round 38, `game_over` is set.

Randomness is drawn from generators seeded with the seed, the round and the purpose (arrivals, breakdowns per line, sickness per step, delays). The same state, decisions and seed therefore always give the same result. `run_many` runs the seeds `seed, seed + 1, …` (Monte Carlo) and reports the mean, standard deviation, minimum and maximum per campaign.

The command line prints one table row per round:

```
uv run --project sim ubs-sim run data/greenfield_start.yaml --rounds 14 [--seed S] [--decisions plan.yaml] [--runs N] [--json out.json]
```

The decisions file maps each round to a list of actions.

### Raw material arrivals

- **Contracted supply.** Raw seed is contracted in advance, because sugar beet seed is biennial. The contracted volumes are in `raw_supply_t_by_campaign`, all estimates:

  | Campaign | Raw seed |
  |---|---|
  | 1 | 3,300 t (today's volume) |
  | 2 | 6,600 t (the target) |
  | 3 | 6,600 t (the target) |

- **Arrival months.** The supply is split over the months by `arrival_share_by_month` (Aug 30 %, Sep 35 %, Oct 25 %, Nov 10 %). Each month's contracted volume arrives in full.
- **Batches.** Batch sizes are between 1 and 35 t: each draw is uniform but leaves room for at least one more minimum batch, and the month's last batch takes the rest. Arrival times are uniform over the month. Each batch becomes a lot. Whether a lot needs steeping (`steeping_share`) and its origin (`origin_fr_share`) are drawn per lot.
- **Where arrivals go.** An arriving lot goes into a raw buffer with room (`from_stage` `raw_receipt` or empty). Otherwise it waits at the raw intake (today's raw storage and the yard), which is unlimited and not our cost.
- **The first step takes from both.** Cleaning (or pre-cleaning, when it is added) takes the lot that has waited longest, from a raw buffer or the raw intake, whether it runs on legacy or on new lines. A raw buffer is an optional investment: in the model it adds storage cost and nothing else, as long as the raw intake has no limit.
- **Lost seed.** Seed that has not finished pelleting is lost at two moments. This covers raw, cleaned, ground and steeped lots, and lots still in pelleting.

  | When | Event | Belongs to |
  |---|---|---|
  | At the start of the round in which the next campaign's raw seed starts to arrive (August of the next year) | `raw_write_off` | The previous campaign |
  | At the end of round 38, when the game ends | `end_of_game_write_off` | Campaign 3 |

  Both work the same way:
  - The lots get status `written_off`.
  - Their raw tons are reported as `raw_written_off_t`, and each loss is listed in the report's `write_offs` with the campaign it belongs to and what the seed was bought for.
  - Nothing more is booked: the raw seed was booked when it was bought (see [Raw material purchases](#raw-material-purchases)), and there are no materials in a lot before pelleting.

  Raw stock therefore never grows from campaign to campaign, and every campaign's lost seed is counted. Pelleted seed is finished and is never written off.

### Opening stock

The game starts with pelleted seed from the campaign before the game, waiting for coating. It amounts to `opening_stock_raw_t` = 3,300 harvested t (an estimate): the `STOCK-*` lots in `greenfield_start.yaml`, 100 lots from 33 harvested t each. Each is 19.69 t of pellets (33 t × today's 19.9 % yield to pelleting × pelleting's 3.0), with 24.354 raw t left after today's process loss. It was bought before the game, so no purchase is booked for it. The stock sits in today's storage after pelleting, so coating, packing and palletizing run from round 1.

### Flow and buffers

- **Order.** Lots go through the steps in flow order. Only lots with `needs_steeping` go through steeping. The others go from grinding to pelleting.
- **Processing.** Each running line processes one lot at a time. Processing time is the lot's tons ÷ the line rate. New lines use the lot's current mass, and legacy lines its harvested tons (`intake_raw_t`). Work happens only in scheduled working time.
- **Mass.** After each step, the lot's mass is multiplied by the line's mass yield (see [Lot quality](#lot-quality)). Its `raw_t` falls only by process loss, and its `intake_raw_t` never changes.
- **Holds.** After a tested step, the lot waits `hold_days` in a buffer before it may continue.
- **Where lots go.** A lot leaving step S goes to a designed buffer whose `from_stage` is S (or empty) and whose `to_stage` is the lot's next step (or empty). The `storage` stage counts as the place between pelleting and coating.
- **Blocking.** If no suitable buffer has room, the line keeps the lot and waits until space frees up. The waiting time is counted as blocked hours, and nothing else is processed on that line meanwhile.
- **When no buffer is designed after a step:**

  | Situation | What happens |
  |---|---|
  | The step runs on legacy | The lot goes to today's storage (unlimited). |
  | No hold after the step | Direct coupling: room for one lot to hand over. |
  | Hold after the step | The step blocks, and a `no_buffer` event is reported. |

- **Picking.** A line takes the lot that has waited longest.
- **Intake cutoff.** Cleaning starts no new lot later than `days_before_end` days before the campaign ends. This is a team decision per campaign (`set_intake_cutoff`), and the default is `intake_cutoff_days` = 45. Unfinished lots stay where they are and continue in the next campaign.
- **Sale.** A lot is sold (shipped) when it leaves palletizing.
- **Carried between rounds:**
  - a lot's progress on its current step
  - the end of its hold
  - lots blocked on a line
  - repairs in progress

### Shifts

| Months | Steps | Working time (estimate) | Crews (locked) |
|---|---|---|---|
| Campaign months 1–3 | All | 24 h, 7 days a week | 4 |
| Campaign months 4–7 | All | 24 h, Monday–Friday | 3 |
| Outside the campaign | Coating, packing, palletizing | 16 h from 06:00, Monday–Friday | 2 (estimate) |
| Outside the campaign | Cleaning, grinding, steeping, pelleting | Closed | 0 |

Operators are not hired one by one. A step that runs employs its shift crews:

- **New lines:** (operators per line per shift + relief operators) × crews. Operators per line come from `Line.operators_per_shift`, with `operators_per_line_per_shift` as the default. Relief operators come from `relief_operators_per_step`.
- **Legacy:** the legacy line's `operators_per_shift` × crews.

Campaign steps employ crews only in the months they run. Named operations roles (maintenance manager, shift supervisors) are hired as staff.

## Decisions

Decisions are the agents' actions. Each is applied to a copy of the state, and the copy is validated with every rule in [Model validation rules](#model-validation-rules). A decision that fails is rejected with the reason, and the rest are still applied.

| Action | Effect |
|---|---|
| `add_machine_spec` | Adds a catalog entry (all numbers as Figures). |
| `add_process_step` | Adds an optional step (`pre_cleaning`, `optical_sorting` or `priming`) to the flow, at one of its allowed places (`after`; see [Process flow](#process-flow)). A step has one place at a time. |
| `remove_process_step` | Removes an added step, if no machine stands on its lines. The locked steps cannot be removed. |
| `add_line` | Adds a line to a process step in the flow (at most 2). |
| `order_machine` | `ordered_round` = now. The full price is booked as capex in the order round (TODO: payment schedule). |
| `set_install_start` | Sets `install_start_round`. Not allowed in the past or after installation has started. |
| `schedule_removal` | Sets a legacy line's `removal_round`. It must be now or later and no later than round 19, and it cannot be changed once the line is removed. |
| `set_intake_cutoff` | Sets a campaign's intake cutoff (days before the campaign ends). Not allowed once the campaign is over. |
| `add_buffer` | Orders a buffer with price, lead time and useful life. It is booked as construction capex. |
| `add_zone` | Adds a zone to a building. |
| `add_building` | Orders a new building with price, construction time and useful life. |
| `order_utility_unit` | Orders a utility unit. It is booked as utilities capex. |
| `hire` | Hires a named role or a consultant (with hours per month). Operators cannot be hired one by one. |
| `fire` | The person leaves after the current round. Notice rules are a TODO. |

## Agent team

The team that plays the game (phase 3, `agents/`). Every number and rule above applies to it. Agents work in English, and the month log is written in Danish by default (configurable).

### Who takes part

- Every staff member employed in the round is an agent with its own system prompt (responsibilities, expertise and what to be sceptical of). Operators are shift crews, not agents. Roles that are not employed take no part.
- Consultants are temporary agents with a specialty (`Hire.specialty`). Their paid hours (`hours_per_month`) are booked by the simulator and cap their output tokens.
- **The project manager makes the final decision.**
- **Models.** The default model plays every role and stage unless the agent config sets a model per role or per role and stage. The controller runs on the small model for its research, but on the default model for its spending review; the project manager's triage and research plan run on the small model; the process engineer, the automation/OT engineer and the project manager's proposals, discussion and decision use the default.
- **The controller must approve every decision that costs money:** `order_machine`, `add_buffer`, `add_building`, `order_utility_unit` and `hire`. Unapproved spending is removed and logged. Without a controller, nothing that costs money passes.

### A round

1. **Triage.** A full round has research, proposals and discussion. A light round has the project manager alone, with no research. The first round of a run (not the first round after a resume), configured rounds and rounds after certain events or rejected decisions are always full. Otherwise the project manager chooses.
2. **Briefing.** Every agent gets:
   - the compressed SPEC,
   - the order deadlines, computed by the code and stated as facts: for each process step, when its new equipment is needed (a campaign step by the first round of each coming campaign, a year-round step by the round its legacy line stops), what is ordered and when it is ready, and for each machine spec in the catalog the last round to order it (lead time plus commissioning, installation on delivery) and the rounds left until then; for each utility, what ordered machines need from when, the ordered units, and when a unit must be ordered for lead times of 3, 6, 9 and 12 months,
   - the planning checks, computed by the code and stated as facts (see [Planning checks](#planning-checks)),
   - the known facts (see below),
   - a summary of the state, including the campaign windows, intake cutoff dates, the yield and raw seed prices per genetic line, the reserve for estimated prices and each legacy line's capacity (raw t per campaign or year, and per working hour), to compare found machines with,
   - last month's report and the team notebook, with its plan items and open questions numbered (P1, O1, ...),
   - the questions for UBS, with the team's estimates and UBS's answers,
   - the price catalog, with the prices UBS has answered first (see [Price catalog](#price-catalog)),
   - the flow (the steps in it, the added ones, and the steps that can still be added) and lot quality: the estimates at intake, the sales minimum, and last month's germination, waste, sorted-out seed and lots below the minimum,
   - in the research calls only (the research plan and the proposals): the research catalog's entries, the most pressing steps first (see [Research catalog](#research-catalog)), at most 3 models per entry and 6 figures per model, and the supplier websites for seed processing (agent config), which agents fetch directly. The other calls do not need them.
3. **Research plan (full rounds).** The project manager hands out concrete research tasks (who, what, why), based on the notebook and the data the machine catalog and the research catalog still lack, and marks the equipment tasks (data on machines or units). Research is for technical data only: prices come from the price catalog, so there are no price tasks. There is a cap on tasks per round and per member; the task states both caps first, and a plan over them is sent back once.
   - **Priority.** The plan lists the tasks most important first. Members research in that order (members without tasks come after), and when the round's budget runs short, the last tasks are cut and logged.
   - **Ordered equipment first.** The code lists what ordered machines depend on that is not ordered yet: the utility capacity ready by the round each machine is ready. A task for such a dependency names the ordered machine (`for_order`), and the code moves these tasks first. A plan that leaves a dependency without a task is sent back once; if it still does, the plan is kept and the month log notes it.
4. **Proposals (full rounds).** Each agent researches with web search and web fetch, up to a quota per round, and proposes decisions with rationales and figures.
   - The project manager names each task's step or area (`stage`). When the research catalog has at least 3 pages with figures for the step of every task a member has, that member's research call runs on medium effort with 5 searches and 4 fetches; otherwise as configured for the role (high for the process engineer and the automation/OT engineer, 6 and 6). A research call may write up to 24,000 output tokens (consultants: the cap their hours give).
   - An agent with research tasks runs at least one web search of its own per task. For equipment data it fetches the supplier websites and searches for datasheets and product pages, not general overviews.
   - For each task it reports its own status (found, partial or nothing found), the findings, the search queries it ran for the task and the sources it used. Queries it lists but did not run are removed after the call and noted in the log (no retry).
   - Partial and nothing found must say exactly what was not found and why.
   - **When an equipment task is done.** It is found when the agent has capacity, power (kW) and dimensions from a datasheet or product page it fetched with web_fetch. Prices are not researched: they come from the price catalog. Until then it is partial, and the agent keeps searching and fetching until the task is done or its quota is used. The prompt states this as a goal, not as a number of searches or fetches.
   - The code checks only that an equipment task reported as found names fetched pages for its technical numbers (`datasheets`). If not, the agent gets one retry; after that the task counts as partial, with a note.
   - The process engineer compares every capacity it finds with the legacy line for that step, flags machines that look out of scale with today's plant, and checks whether they are laboratory or pilot models.
   - Agents start from the research catalog. Every page an agent fetches is added to it after the agent's call.
   - There are no supplier quotes in the simulation: nobody answers a request for quotation. The team prices from the price catalog and decides, and the controller keeps a reserve.
   - If a report breaks these rules, the agent gets one retry. After that, the task is logged as not done.
5. **Discussion (full rounds).** The project manager challenges proposals over up to N exchanges, but never their own proposals. A risk manager, if employed, first challenges the largest proposals.
6. **Decision.** The project manager submits the decision list.
   - It is validated against the simulator's schema and rules, by applying it to a copy of the state.
   - Errors are sent back for one retry.
   - Decisions that are still invalid are dropped and logged.
   - The project manager also lists new questions for UBS, each with the estimate the team works with until UBS answers (see [Questions for UBS](#questions-for-ubs)).
   - **Alternatives and key assumption.** Each decision names the options not taken (waiting or doing nothing included), each with why not in one line, and its key assumption: the number or assumption it rests on most, and what would have to change to decide otherwise. A decision without them is noted in the month log, not sent back.
   - **Look back.** From round 2 the project manager starts with four short points on last round's decisions: what was expected, what happened, which of their key assumptions were confirmed or refuted, and what is adjusted. The task lists last round's decisions with their key assumptions. It goes at the top of the month log.
   - The project manager closes the notebook's open questions that are answered or no longer relevant and its plan items that are done or out of date, by number and with a reason. Numbers that do not exist are sent back for the retry.
   - **Known facts.** The project manager adds facts the team has established (`add_facts`, one sentence with its basis) and closes facts that no longer hold (`close_facts`, F1, F2, ...). There are at most 10, including the agent config's `known_facts`, which every run keeps and which cannot be closed. A decision over the cap is sent back once; new facts still over it are left out and logged. The code keeps the facts, not the summarizer. The briefing shows them as settled, not to be researched or debated again. The first: industrial pelleting lines are built by integrators, there are no public datasheets at this size (research, round 3), and they are ordered on an estimate with a reserve.
7. **Review.** The controller approves or rejects each decision that costs money, and keeps a reserve for estimated prices (see [Estimates and the reserve](#estimates-and-the-reserve)).
   - Each order in the review shows its deadline: when it is needed, the last order round, the slack, and the round it is ready if ordered now (see [Order deadlines](#order-deadlines)).
   - The code has checked the sources before the review, so the controller does not judge them. It judges the money and the timing, and treats the known facts as settled.
   - **Steering committee.** If the controller itself rejects an order that the project manager decided, and the order's slack is 0 or below, the run stops before the simulation and asks the user (the steering committee). It shows the order, both reasons, the deadline and slack, and the effect on the budget. The user answers approve or reject, with a reason. An approved order goes back into the decision list, in its place. The question and the answer go into the month log under "Styregruppen". The run writes the question to `runs/<run_id>/steering/`, sends a desktop notification, and waits for an answer typed in its terminal (when it has one) or written by `ubs-agents steer <run_id> godkend|afvis --begrundelse "..."`. It waits at most `steering_timeout_minutes` (60; `--steer-timeout` sets it, null waits as long as it takes): then the controller's rejection stands, the month log and the decision log say the time limit ran out, and a later answer is refused. With `--no-escalation` nobody is asked and the controller's rejection stands at once.
8. **Simulation.** `simulate_round` plays the month with the approved list.
9. **Campaign retro.** After the round in which a campaign's result is final (rounds 19, 31 and 38: the round before the next campaign's raw seed arrives, and the last round), the project manager writes a retro: what went well, what the team would do differently, and what it learned about the plant, at most 10 points in all. Its only numbers are the code's campaign overview (pelleted, arrived and lost raw seed, seed not pelleted yet, sold, cost per unit, budget, overruns, downtime and blocked hours per step, bottlenecks, Industry 4.5, each round, and the earlier campaigns), which it must quote, not estimate. The code checks every number in the retro against the overview (by its unit, and by the topic around it such as "written off" or "pelleted"); one more than 10 % from every figure it can come from is marked "afviger fra simulatoren" in the retro file, the month log's notes, the decision log and the notebook's lesson. It is saved in the decision log and in `runs/<run_id>/log/retro_campaign_X.md`. In these rounds every stage leaves a little more of the round's budget for it.
10. **Log and notebook.** The month log is written, and the round's structured decision log (decisions, rejections, the steering committee, disagreements, research, estimates, sources, questions for UBS, the look back and the retro, each agent text with its translation). The shared notebook (plan, open questions, assumptions, earlier decisions) drops the items the project manager closed, then takes in the round. It keeps at most 10 plan items and 10 open questions (configurable), the most important first, and is trimmed to its token limit. The retros' "learned" and "do differently" points are the notebook's lessons, a fixed section every briefing shows: at most 10, not counted against the plan items; older lessons are compressed to make room for new ones.

### Sources

- A figure's source must be a URL retrieved with web search or web fetch in the run, a URL in the research catalog, or `SPEC.md#<section>`. Anything else must be an estimate with a rationale.
- A source that was never retrieved and is not in the research catalog takes only what rests on it. The figure that cites it is removed, a research result loses the URL, and the month log notes it; the rest of the agent's research and proposals stays.
- A proposal becomes invalid only when one of its decisions uses such a source, since a decision cannot do without one of its numbers. The agent then gets one retry. If the decision still uses it, that proposal alone is dropped and logged.

### Research catalog

`data/research_catalog/` is shared across rounds and runs, and kept in git.

- **What it holds.** One YAML file per fetched datasheet or product page:
  - the supplier,
  - the products on the page, each with its kind, the steps or areas it serves, and its figures (number, unit and conditions, copied from the page),
  - notes (scale, ATEX, what the page does not give),
  - the URL and the date it was fetched.
- **How it grows.** After each agent's research call, the summarizer model extracts every page the agent fetched, from the full page (a PDF as a document). It keeps at most 12 products per page, the ones closest to the plant, and names the others in the notes. Pages without technical data are kept too, so they are not fetched again. An extract that is cut off at the output limit, also after its retry, is not saved: a partial extract would tell the team not to fetch the page.
- **How it is used.** The briefing shows at most `catalog_briefing_entries` (30) entries, chosen by steps in turn (round-robin): first the steps that cannot wait (last round's bottleneck, a step without ordered equipment whose last order round for its next need has come for the best spec the plant knows, and the supply when an ordered machine will lack a utility too late for a unit with the shortest lead time), then the steps of the flow without ordered equipment, then the rest (steps with equipment, optional steps not in the flow, the other areas), each group in flow order. Each turn a step adds its best entry not shown yet: industrial scale before laboratory or pilot (as the entry's notes say; not in the laboratory and sampling areas), a datasheet (PDF) before a web page, more figures first. An entry shows at most 3 of its models for the step, with 6 figures each. The pages read without technical data are listed too. Catalog URLs are valid sources, and count as fetched datasheets, without a new fetch.
- **Fetching again.** An agent fetches a catalog page again only if something specific is missing in its extract, and lists the page with what was missing. The page is then extracted again with that in focus. A catalog page fetched again without a reason is noted in the month log and its extract is kept.

### Order deadlines

The code computes them from each item's lead time and commissioning, with installation on delivery. A campaign step's new equipment is needed by the first round of each coming campaign; a year-round step's by the round its legacy line stops; a supply unit by the first round an ordered machine would lack it (at the latest by the next campaign). The briefing states them as facts (see [A round](#a-round)), and the controller's review shows them per order.

### Planning checks

Facts the code computes from the state, in the briefing after the order deadlines, each with when the item is needed, the last round to order it and the slack (until the last campaign has started):

- **Germination holds without a buffer.** A tested step whose new equipment starts (its first ordered process machine is ready and its legacy line has stopped) without a buffer for the hold after it, ready by then. The last order round is shown for the buffer lead times the plant already has (else 2, 3 and 4 months).
- **Ordered equipment without supply.** Ordered machines that would wait for utilities when they are ready (the simulator's supply order), per utility, with the shortfall and the last order round for a unit (lead 3, 6, 9 and 12 months).
- **Industry 4.5 covered in part.** For the requirements the ordered equipment does not cover everywhere: the steps and lines not covered (2, 3, 4, 7), the critical machines without automatic data (1), the process machines without predictive maintenance by spec or kit (5), and no ERP link (6). The last order round uses the quickest spec in the catalog that adds the requirement, if any.

### Price catalog

`data/research_catalog/prices.yaml` holds a price basis per equipment category. It is shared across runs and kept in git.

- **Categories.** Cleaning and calibration, grinding, steeping, pelleting incl. drying, coating, packing, palletizing, silos and buffers, utilities, the seed laboratory (explicitly X-ray/CT and multispectral seed imaging), and a hall per m².
- **How it is built.** `ubs-agents build-price-catalog` researches it once, with one call per category (model, effort and web quota in the agent config). Each call looks for real numbers in:
  - contract values in EU public tenders (TED) and national tender sites,
  - asking prices on used-machine markets,
  - investments in seed plants published in annual reports and press releases.

  A category is done only when the call has searched EU tenders (TED) and fetched and read at least one source, or has documented that nothing relevant exists. The task states this as a goal, not as a number of searches.
- **What each category holds.** One or more priced items, each with a unit, a value, an interval [low, high], a confidence, the basis (how the sources lead to the value: currency, year, new or used, scaling) and the sources with what each gives. Sources must have been retrieved in the call. After a retry an unknown source is removed, and an item left without sources becomes low confidence. An item without sources is an estimate with low confidence.
- `--dry-run` shows the worst case per category without calling the API. A category already in the file is kept unless `--redo` is given, so a stopped build continues where it stopped.
- **Whole-plant benchmarks.** `whole_plant_benchmarks` holds what whole seed plants, or large parts of them, cost, with sources and a note on how far they compare (first: KWS Einbeck, EUR 51 million, 2019-2022). The team compares its total budget with them. They are kept by hand, and a build leaves them as they are.
- **How it is used.** The briefing shows the catalog and the benchmarks. Research is for technical data only: agents do not search for prices. They price a decision as an estimate from its category, scaled to the item, with the catalog's interval and confidence (lower when they scale far), and name the category in the basis.
- **UBS first.** A price UBS has answered replaces the catalog. The briefing lists answered UBS questions about prices or costs above the catalog.

### Estimates and the reserve

- **Technical data** (capacity, power, utilities, dimensions) should come from supplier datasheets. An agent estimates technical data only when no datasheet gives it.
- **Prices** come from the [price catalog](#price-catalog), as estimates. **Lead times** are estimated too. The estimate states:
  - its basis: the price catalog's category, or comparable plants or lines, and the order of magnitude,
  - an interval `[low, high]` that contains the value,
  - a confidence: low, medium or high.
- Every estimate in a decision needs a confidence. Estimates of a price, a maintenance cost, a lead time or a construction time also need an interval. An agent that estimates technical data without having run a single web search in the call is sent back once. Prices, lead times and other planning numbers need no search first.
- **The reserve.** The controller may approve orders at estimated prices, but must keep a reserve free in the capex budget: a share of each estimated price, by its confidence. An estimate without a confidence counts as low.

  | Confidence | Reserve |
  |---|---|
  | High | 5 % |
  | Medium | 15 % |
  | Low | 30 % |

  The shares are estimates (`estimate_reserve` in the agent config).
- After the controller's approvals, the free budget must cover the reserve for all equipment bought at estimated prices whose price is not final yet. A machine's price becomes final in its delivery round; a buffer's, building's or utility unit's when it is ready. The reserve is held through that round, because the simulator may raise the price in it (a price overrun, see [Random events](#random-events)), and released after it.
- If the approvals break the rule, the controller gets one retry. After that, the latest orders at estimated prices are rejected until the reserve is covered.
- The briefing and the month log show the reserve.

### Questions for UBS

- The questions only UBS can answer are kept in `data/questions_for_ubs.md`, shared by all runs. Each question has:
  - an id (`Q-001`, …),
  - where it was first asked (run and round),
  - the team's estimate meanwhile,
  - the model values the answer would change ("Påvirker", scenario paths),
  - an empty field "Svar fra UBS".
- The project manager raises new questions with the team's estimate. The summarizer model translates them, maps them to model values and leaves out questions the SPEC, the briefing or the file already answers. Questions already in the file (open or answered) are not added again.
- Every briefing lists the open questions with the team's estimates, which the team must not ask again, and the answers, which the team uses instead of its estimates.
- **Applying answers.** `ubs-agents apply-answers` reads the answers that have not been applied yet. The summarizer model lists the scenario values each answer gives, quoting the words of the answer, and the command shows those changes without changing anything. `--apply` then makes exactly the changes shown:
  - each value in the scenario gets the new number, with `source: SPEC.md#answers-from-ubs` (legacy numbers stay estimates that cite the answer),
  - each answer gets a row in [Answers from UBS](#answers-from-ubs),
  - the question moves to "Besvaret".

  If the files changed after the preview, nothing changes, and the new plan is shown instead.

### Cost control

- **Run cap.** `--max-usd` is a hard cap for the run. Before every call, its worst case must fit in what is left. The worst case is priced the way the API bills a call with web tools: full output, every allowed search and fetch returning a full-size result (sizes measured in the agent config), the prompt and the results written to the cache, and every step of the server-side tool loop reading what came before. A retry carries the first attempt's conversation; its documents count by their pages (a PDF) or characters (text), not by the characters of their base64 data. A model with a higher price for long prompts (the small model above 100K tokens) is priced at it when the prompt can be that long. If the full quota of searches and fetches does not fit, the call gets fewer (fetches first, at least one search) and the month log notes it. If even that does not fit, the run stops cleanly: the state of the last completed round is saved, and `resume` continues from there. Between rounds the run also stops when less is left than one round's cap (`max_usd_per_round`), so it never pays for a round it cannot finish; the first round of a `run` or `resume` always starts.
- **Account refusals.** When the API refuses the account itself (authentication 401, permission 403, a 429 quota, or a 400 about the usage limit, credit or billing), every further call would fail too. The run stops after its last completed round with status `account_blocked`: the round under way is neither finished nor simulated, its paid calls are recorded, and `resume` continues from there once the account works again (as after `budget_exhausted`).
- **Retries.** A retry sends the same tools as the first attempt, because the first attempt's thinking is bound to its tool list. If the retry's worst case does not fit with those tools, the first attempt's thinking is left out of the retry and the web tools are cut. If the retry fails at the API, the first attempt's answer is used, as after a retry that did not fix it. An answer cut off at the output limit counts as an error, even when its submission is there, since the submission may be incomplete.
- **Round cap.** A round has its own cap (USD 3.50). Each stage leaves a reserve for the ones after it: research (with its plan and the catalog extracts) leaves the discussion's and the decision's reserves, the discussion leaves the decision's, and the decision leaves the controller's review's. Research is cut first, from its least important tasks; the discussion and the review are not cut for research.
- **Caching and accounting.** System prompts and the compressed SPEC are prompt-cached for an hour. The messages are cached only in calls with web tools, whose steps read them again; a call without web tools is one step, and caching its briefing would cost more than it saves. Tokens, web searches and USD are recorded per call, agent and round.
- **Slips fixed by the code.** A list field sent as one text becomes a list, a number in `figures` may leave out its interval (one that does not hold the value is dropped), and a sourced number drops an interval or confidence. None of these costs a retry.
- **Web tools.** The basic tool versions are used (`web_search_20250305`, `web_fetch_20250910`), with a cap on the content of one fetched page. The versions with dynamic filtering failed in the diagnostic of 19-12-2026: the filtering code the model wrote crashed on both tools. The version is set in the agent config. Every call keeps the raw web tool blocks and their error codes.

### Month log

There is one log per round, stored in the database and as `runs/<run_id>/log/round_XX.md`. It has these sections:

- decisions, and who proposed them
- rejected decisions (by the project manager, controller, validation or simulator) with reasons
- the steering committee ("Styregruppen"): each escalated order, the project manager's and the controller's reasons, the deadline and slack, the budget effect, and the answer with its reason
- research: each task (who, what, why), its status (found, partial, nothing found, not done), the result, the search queries and the sources
- open questions: at most 8, most important first, with duplicates merged and nothing the SPEC or the briefing already answers
- questions for UBS: the team's new questions with their id, the estimate meanwhile and the model values they affect. Questions already in `data/questions_for_ubs.md` are named by their id.
- disagreements: who argued what, who won and why
- sources, and what they were used for
- estimates, with their interval, confidence and rationale
- staff changes and consultant hours
- a summary of the round report, including the reserve for estimated prices and lot quality
- costs per agent

Decisions, sources, numbers, staff, the report and costs come straight from structured data. The summarizer model writes the free texts in the log language: the summary, the open questions, the questions for UBS, the disagreements, and translations of rationales, rejection reasons, estimate rationales and research results.

## Staff and wages

**(locked)** Wages include pension and supplements. Rates assume **1,924 hours per year** and **7.46 DKK per EUR**.

| Wage class | DKK/h | EUR/h | EUR/year (1,924 h) |
|---|---|---|---|
| Blue collar | 240 | 32.17 | 61,898 |
| White collar | 350 | 46.92 | 90,268 |
| Management | 500 | 67.02 | 128,954 |
| Consultant | 2,000 | 268.10 | paid hours only, no notice period |

**(locked)** Roles:

| Role | Wage class | When | Paid from |
|---|---|---|---|
| Project manager | Management | Core team at start | Capex budget |
| Process engineer | White collar | Core team at start | Capex budget |
| Automation/OT engineer | White collar | Core team at start | Capex budget |
| Controller | White collar | Core team at start | Capex budget |
| Data/ML developer | White collar | Can be hired later | Capex budget |
| Risk manager | Management | Can be hired later | Capex budget |
| Consultant | Consultant | Any time | Capex budget |
| Maintenance manager | Management | Can be hired later | Opex |
| Shift supervisor | Blue collar | Can be hired later | Opex |
| Operator | Blue collar | Runs the lines (shift crews) | Opex |

**(locked)** Two groups of roles are paid from different places:

- **Project roles** are paid from the capex budget: project manager, process engineer, automation/OT engineer, controller, data/ML developer, risk manager and consultants.
- **Operations roles** are paid from opex and count in cost per unit: maintenance manager, shift supervisors and operators.

## Random events

**(locked)** The game includes random events: machine breakdowns, delayed deliveries, price overruns and sickness. All probabilities and durations are estimates in `sim_params`.

- **Breakdowns** happen only on new lines, while the line is busy.
  - The time to failure is exponential, with the combined failure rate of the line's process machines.
  - A machine's MTBF, in running hours, is its spec's `mtbf_h`. If that is not set, it is `default_mtbf_h_by_stage` for the line's step (estimates):

    | Step | MTBF (h) | Why |
    |---|---|---|
    | Pre-cleaning, cleaning and calibration | 400 | Few moving parts (screen drive, fan, deck); an unplanned stop about every two to three weeks of 24/7 campaign |
    | Optical sorting | 300 | Ejectors, cameras and air supply |
    | Grinding | 250 | Wear parts: abrasive elements, brushes, belts |
    | Steeping and priming | 500 | Tanks, pumps and valves |
    | Pelleting incl. drying | 250 | Many units in series: pans, dosing, dryer, conveyors |
    | Coating | 300 | Batch rotor and dosing pumps |
    | Packing | 150 | Weigher, counter and bagger; short jams are a performance loss, not breakdowns |
    | Palletizing | 1,000 | Robot cell |

  - The repair time is exponential with the machine's MTTR (`mttr_h`, or `default_mttr_h` = 4 h, an estimate: most repairs are belts, bearings, screens and sensors at 1-4 h, a few are motors or gearboxes at 8-24 h with a spare on site).
  - The OEE availability is not converted to breakdowns: what it loses beyond them slows the line (see [Machines](#machines), line rate). UBS's own stop log would replace these estimates (Q-034).
  - A broken machine stops its line, and a repair can run into the next round.
- **Delayed deliveries.** When a machine is due for delivery, it is delayed with probability `delivery_delay_probability` by 1 to `delivery_delay_max_months` rounds. If `install_start_round` falls before the new delivery round, it is moved to the delivery round.
- **Price overruns.** An estimated price can turn out higher when it becomes final: a machine's in its delivery round (after any delay), a buffer's, building's or utility unit's in the round it is ready.
  - The probability depends on the estimate's confidence (`price_overrun_probability`; an estimate without one counts as low). The defaults are low 50 %, medium 25 % and high 10 %.
  - The overrun is drawn evenly between 0 and `price_overrun_max_share` of the estimated price (default 30 %). It is booked as capex on the asset and depreciated with it.
  - A sourced price is final as it is.
  - The budget may never be exceeded. An overrun is booked up to the free budget (one euro stays free for the rounding of the month's postings), and the event says how much it could not cover.
  - The defaults are estimates (TODO). A state saved before these parameters existed gets them when it is loaded.
- **Sickness.** On every working day, each operator of a step with new lines is absent with probability `sickness_absence_rate`. Relief operators cover absences. If more are absent than the relief can cover, lines stand still that day, starting with the last line.

## Economics

Per round, the simulator posts:

| Item | How it is computed |
|---|---|
| Operations staff (opex) | Shift crews of running steps × blue-collar monthly wage, plus hired operations roles. |
| Energy (opex) | Electricity kWh × `electricity_eur_per_kwh`, plus heat kWh × `heat_eur_per_kwh`. |
| Maintenance (opex) | `maintenance_eur_per_year` ÷ 12 for operational machines and ready utility units. Legacy is charged per harvested ton. |
| Storage (opex) | Average tons in buffers and today's storage (not the raw intake) × `storage_eur_per_t_month`. |
| Raw material (opex) | The raw seed bought in the round: each lot that entered its first process step, at its genetic line's price × its harvested tons; at the end of a campaign window, the campaign's raw seed that never entered processing (see [Raw material purchases](#raw-material-purchases)). |
| Materials (opex) | The materials the lots sold in the round carry: `materials_eur_per_t` for each step a lot went through × the mass that went into it (see [Lot quality](#lot-quality)). They are booked when the lot is sold, so they fall in the same campaign year as its units. A stopped lot's materials are in its write-off instead. |
| Write-off (opex) | The materials in lots stopped below the sales minimum. Lost raw seed itself (process loss, stopped lots, seed not pelleted in time) is not written off: it was booked when it was bought, and the loss shows as fewer units. |
| Project wages (capex) | Project roles and consultants, every round. |
| Depreciation (non-cash) | Straight-line from the round an asset becomes ready, over its useful life. Project wages are not depreciated (TODO). |

Energy is computed like this:

- **New lines:** each operational machine on a running line uses, for every busy hour, its power plus its compressed air (× `compressed_air_kwh_per_nm3`) plus its extraction (× `extraction_kwh_per_1000_m3`), all as electricity. Its heat is counted as heat.
- **Machines that are not on a line** (lab, IT and so on) use their power all month.
- **Legacy:** kWh per harvested ton.

Cost per unit:

- **Units.** 1 unit = 100,000 seeds. Units = tons sold × 10,000 ÷ the pellet's thousand-kernel weight (`pellet_tkw_g`, in grams). With 40 g that is 250 units per ton.
- **Cost per unit** = (opex + depreciation) ÷ units sold. It is reported per round and per campaign year.

## Scoring

**(locked)** The score has three components:

1. **Cost per unit**, including depreciation: (opex + depreciation) ÷ units sold over the campaign year, from August to July. The last campaign year ends with the game in February. A write-off counts towards the campaign whose raw seed was lost, even when it is booked in the next campaign year. The end-of-game write-off in round 38 counts towards campaign 3.
2. **Tons per campaign**: raw-seed tons finished in pelleting inside the campaign window (see [Campaign](#campaign)).
3. **Number of Industry 4.5 requirements met**, from 0 to 7, at the last round of the campaign window.

## Calibration

The first sanity check of the simulator: **campaign 1 with legacy lines only and no decisions must give about 3,300 harvested t (±10 %)**, like today's plant. With the lot-quality defaults it gives 3,252 t on average over seeds 1–5, because the germination tests stop the lots below the sales minimum (see [Lot quality](#lot-quality)); without a sales minimum, 3,292 t. The test is `sim/tests/test_calibration.py`, which runs seeds 1–5.

Today's process loss is calibrated too: the legacy lines get 19.9 % of the harvested mass to pelleting (the 27 % cap × 0.82 × 0.90), against UBS's "about 20 %" (orally, not confirmed). The same test file checks it. The yield does not change the tons: legacy capacity is per harvested ton. With 3,000 EUR per harvested ton on average, campaign 1's cost per unit is about 27 EUR (26.6–28.0 over seeds 1–5), most of it raw material; a harvested ton gives about 149 units.

**Check against sales (not calibrated yet).** UBS sold 1,885,000 units last year, across fodder beet, multigerm, chicory and conventional monogerm (Mikkel, 2026-12-20; Q-028).
- The model gives about 149 units per harvested ton: about 0.5 million units from 3,300 t.
- If the 3,300 t covers all products, the sales correspond to about 570 units per ton. Then the yield (20 % to pelleting) or the pellet weight (40 g per 1,000) is wrong.
- The mass yields before the yield model gave 574 units per ton.
- The model is not recalibrated until UBS answers which products the 3,300 t covers (Q-029) and how many of the units were conventional monogerm (Q-030).

The calibration uses the current scenario: contracted supply of 3,300 t in campaign 1 and the opening stock. Since the supply equals today's volume, campaign 1 can never give more than 3,300 t. The question is therefore how much capacity today's plant needs to pellet all of its contracted seed within the window.

**Criterion:** the legacy capacity of the four campaign steps (cleaning, grinding, steeping, pelleting) is the smallest value, in steps of 25 t, at which campaign 1 pellets at least 99 % of its contracted raw seed on average over seeds 1–10. A larger value would overstate today's capacity.

Sweep, mean of seeds 1–5 (seeds 1–10 for the three values from 4,225 t), with every other parameter at its `greenfield_start` value:

| Capacity (raw t per campaign of working hours) | Campaign 1 pelleted | Share of 3,300 t |
|---|---|---|
| 3,300 | 2,513 t | 76.1 % |
| 3,900 | 3,003 t | 91.0 % |
| 4,100 | 3,158 t | 95.7 % |
| 4,200 | 3,247 t | 98.4 % |
| 4,225 | 3,255 t | 98.6 % |
| **4,250** | **3,278 t** (range 3,209–3,300 t) | **99.3 %** |
| 4,275 | 3,287 t | 99.6 % |
| 4,300 | 3,300 t | 100 % |

**Chosen: 4,250 t.** The value is above 3,300 t because each step gets less than a full campaign of working time:

- cleaning stops 45 days before the end (the intake cutoff),
- every lot waits 2–3 × 14 days in holds before pelleting, so pelleting starts late.

About 1 % of campaign 1's raw seed is not pelleted by the end of February. It is written off when campaign 2's seed arrives.

The year-round steps (coating, packing, palletizing) keep 3,300 t per 12 months. Until they are removed (by round 19), that keeps about one campaign of pelleted seed in stock, which is the starting situation.

The calibrated value depends on the intake cutoff, the hold days, the arrival schedule, the contracted volume and the shift hours. It must be redone if any of them change, or when UBS confirms what its 3,300 t measures (TODO).

## Data provenance

**(locked)** Every number in the model is tagged as either **source** (with a URL) or **estimate** (with a rationale). In the model this is a `Figure`:

```yaml
capacity_t_per_h: {value: 2.5, estimate: "Rationale for the number"}
budget_eur:       {value: 30000000, source: "SPEC.md#greenfield-and-budget"}
```

- Exactly one of `source` and `estimate` must be set.
- A `source` is an http(s) URL. Locked game rules use `SPEC.md#<section>`.
- An estimate that is a known placeholder contains `TODO` in its rationale. `FactoryState.open_estimates()` lists all of them.
- An estimate may also carry a `confidence` (low, medium or high) and, for a number, an `interval` `[low, high]` that contains the value. Both are allowed only on estimates. The agent team sets them on its own estimates (see [Estimates and the reserve](#estimates-and-the-reserve)).
- Assumptions that are not numbers carry the same tag as a `basis`, for example `GerminationHold.basis`.
- **Simulation state is not tagged**, because it is derived from tagged inputs. This covers:
  - the current round
  - order, installation, hire and removal rounds
  - tons and raw tons in a lot, its progress, the end of its hold, its campaign, its germination and waste share, the materials put into it, the step after which it was stopped, and measured test results
  - delivery delays and repairs in progress
  - consultant hours
  - intake cutoffs (team decisions)
  - ledger postings
  - hourly rates, which are copies of the locked rates and are validated against them

## Model validation rules

Loading a state fails if any of these is broken:

- At most 2 lines per process step. Each process step appears exactly once, and all process steps are present.
- Ids are unique, and every reference resolves (machine to spec, zone and line; buffer to zone; lot to line or buffer). Lines and buffers do not share ids.
- Committed capex (booked + ordered but unbooked + project wages to round 38) ≤ the capex budget.
- Each staff member's wage class and hourly rate match their role. Consultants have hours per month, and nobody else does.
- A machine's ATEX rating ≥ its zone's classification, and its height ≤ the building's clear height. Lab instruments are in an analysis lab.
- Nothing is installed in a new building before the building is ready.
- Legacy and new equipment never produce on the same step in the same round.
- A new machine in its step's legacy zone starts installation after the removal round. Every legacy line's zone exists.
- A machine's `install_start_round` is never before its delivery round and is only set on ordered machines.
- Nothing is ordered, hired or posted after the current round.
- Every legacy line's `removal_round` is at most 19. After round 19, every legacy line has one.
- A lot on germination hold has an end time, and only a lot being processed has progress.
- An intake cutoff is not longer than its campaign.
- Every `Figure` has exactly one source or estimate, and every legacy number is an estimate.

"Must be designed in" requirements, such as having an analysis lab, are **not** load-time validation. A fresh greenfield state is valid but incomplete. A design checklist will be added in a later phase.

## Answers from UBS

Answers from UBS to the questions in [data/questions_for_ubs.md](data/questions_for_ubs.md). `ubs-agents apply-answers` adds a row per answer. A model value that an answer changed points here (`SPEC.md#answers-from-ubs`). The raw material value has its own section, [Raw material value](#raw-material-value).

| Id | Question | Answer from UBS | Values changed | Date |
|---|---|---|---|---|
| Q-002 | What does the 3,300 t baseline measure? | Raw material at intake, including sticks, stones, foreign seed and multigerm (Mikkel). | The campaign measure counts harvested tons (`intake_raw_t`), see [Campaign](#campaign). Legacy capacity (4,250 t) is per harvested ton and unchanged. | 2026-12-20 |
| Q-026 | Do the four germination tests run in parallel, with the lot standing still? | Yes (Mikkel). | `germination_holds[*].hold_days` (14) now has this section as its source, see [Germination tests](#germination-tests). Which transitions are tested is still an estimate. | 2026-12-20 |
| Q-027 | Does the raw seed's purchase price depend on the genetics? | Yes (Mikkel). | One price per genetic line (`raw_purchase_eur_per_t_by_line`, estimates, Q-022), see [Raw material purchases](#raw-material-purchases). | 2026-12-20 |
| Q-028 | How many units did UBS sell last year? | 1,885,000 units, across fodder beet, multigerm, chicory and conventional monogerm (Mikkel). | None: a control figure, see [Calibration](#calibration). Not recalibrated until Q-029 and Q-030 are answered. | 2026-12-20 |

## Open points (TODO)

- [x] **What 3,300 t measures:** raw material at intake, including sticks, stones, foreign seed and multigerm (Q-002). The campaign measure counts harvested tons; the calibration holds.
- [ ] **Yield:** the cap (27 %), how the loss splits into inherent loss and process loss, and over cleaning, calibration and grinding (estimates; Q-023, Q-024). Whether sorted-out material has a sales value (none now; Q-025). Today's 20 % to pelleting is oral and not confirmed.
- [ ] **What 1,000,000 DKK/t covers:** harvested raw material or usable seed, cost price or sales value, and the purchase price per harvested ton per genetic line (3,000 EUR on average now; Q-022).
- [ ] **Lots per campaign:** how many lots there are per campaign, and how lots relate to the 1–35 t arrival batches (one batch = one lot for now).
- [ ] **Raw material arrival:** the contracted volumes (3,300 / 6,600 / 6,600 t), the arrival months and the batch size distribution are estimates.
- [ ] **Other tests:** which tests besides germination exist, with their durations and transitions.
- [x] **Test results:** every test measures the lot's germination, and a lot below the sales minimum is stopped at the first such test and written off (see [Lot quality](#lot-quality)). The germination at intake, the minimum and the material values are estimates (Q-018, Q-019, Q-021).
- [ ] **Faster holds:** `hold_days` can be reduced per step, but no investment does it yet.
- [ ] **Hiring and firing:** rules for hiring and firing (notice periods, recruitment lead time, limits). Firing takes effect from the next round for now.
- [ ] **Germination holds:** LAB must confirm which transitions are tested. UBS has confirmed that the tests run in parallel while the lot stands still (Q-026).
- [ ] **Site measurements:** plot, building footprint, clear height, gates and zone areas are placeholders.
- [ ] **Seed spectrum:** size fractions and quality bounds per step, including the pellet size that fits the seed drills.
- [ ] **Pellet figures:** the real thousand-kernel weight of the pellet (40 g now) and the pelleting mass yield (3.0 now). The other mass yields are estimates too (Q-003).
- [ ] **Legacy operation:**
  - Today's operators per shift for each step.
  - Which zone each legacy line occupies. All are placed in the production hall (`Z-PROD`) for now.
  - Today's energy and maintenance per harvested ton (60 kWh/t and 15 EUR/t now).
- [ ] **Opening stock:** confirm the pelleted stock at the start of the game (from 3,300 harvested t now).
- [ ] **Shifts and seasonal staff:** the working hours of each shift pattern, and whether campaign crews are paid outside the months their step runs (they are not, for now).
- [ ] **Industry 4.5 evaluation:** confirm the rule in [Industry 4.5 evaluation](#industry-45-evaluation), including the list of key parameters for requirement 4.
- [ ] **Random events:** confirm the probabilities and durations. Add delays for utility units, buildings and buffers.
- [ ] **Energy:** prices, the compressed air and extraction conversion factors, a diversity factor for utility demand, the energy profile of machines that are not on a line, and energy used during commissioning.
- [ ] **Scoring:** how the three score components are weighted or combined.
- [ ] **Depreciation:** useful lives per asset class, and whether project team costs are capitalised (depreciated) or left out of cost per unit.
- [ ] **Payments:** orders book their full price in the order round. A payment schedule (deposit, delivery, acceptance) may follow.
- [x] **Raw material cost:** raw seed is booked at its purchase price per harvested ton and genetic line when it enters processing, and lost seed is not written off at the raw material value (see [Raw material purchases](#raw-material-purchases)). The prices are estimates (Q-022).
- [ ] **Agent team:** confirm the triage rule for light rounds, the size of the discussion, the reserve shares for estimated prices (5 / 15 / 30 %), and whether the project manager may revise the list after the controller's review (today the rejected items are simply removed).
- [ ] **Storage of delivered machines:** a machine waiting between delivery and `install_start_round` takes no space now. It may later need to occupy (and pay for) warehouse space.
