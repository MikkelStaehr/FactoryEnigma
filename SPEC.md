# UBS Greenfield Sim: Specification

This document holds the game rules. Rules marked **(locked)** are fixed by the game design: agents and scenarios may not change them. Unresolved questions are collected under [Open points (TODO)](#open-points-todo).

The factory twin in `sim/src/ubs_sim/` implements these rules. Locked numbers are in `rules.py`, and each one points back to the section of this document that defines it (for example `SPEC.md#campaign`).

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

## Germination tests

- **(locked)** Four germination tests between process steps: 2 × 7 days and 2 × 14 days.
- **(locked)** A lot stands still until all its tests are complete.
- **Estimate, pending confirmation from LAB:**
  - The four tests run in parallel, so a lot is held for **14 days** per transition.
  - Tests are done after `cleaning_calibration`, `grinding`, `steeping` (when applied), `pelleting` and `coating`. There are no tests after `packing` or `palletizing`.
- A lot on hold occupies buffer capacity, so holds must be designed into the buffer layout.

## Campaign

- **(locked)** Campaign window: 1 August to the end of February, which is 7 rounds.
- **(locked) Today's plant (baseline):**
  - 3,300 t per campaign.
  - 2 lines in cleaning and 2 lines in pelleting.
  - 4 shift crews in the first 3 months of the campaign, then 3.
- **(locked) Target:** 6,600 t per campaign in the same window.
- Coating, packing and the steps after them run all year (see [Year-round operations](#year-round-operations)).

## Lines and coupling

- **(locked)** At most **2 lines per process step**.
- The team decides how steps are coupled: buffers, direct transfer, shared conveying and so on.

## Year-round operations

- **(locked)** Coating and packing run all year. Coating is done to order.
- All processed seed is sold.

## Greenfield and budget

- **(locked)** The factory is rebuilt in the existing building, where factory and warehouse share one roof. All existing equipment is removed (see [Legacy equipment](#legacy-equipment) for the transition).
- **(locked)** The whole plot may be used for new buildings (for example a delivery warehouse). Building permits are assumed granted.
- **(locked)** Heat, power, compressed air and dust extraction are built new and paid from the budget.
- **(locked)** Budget: **EUR 30 million** for investment. It may never be exceeded.

The ledger keeps capex and opex apart:

| | Paid from the EUR 30 million? | In cost per unit? | Contents |
|---|---|---|---|
| `capex_budget` | Yes | Through depreciation | Machines, construction, utilities, project roles' wages, consultants |
| `opex` | No | Yes | Operations staff's wages (maintenance manager, shift supervisors, operators), energy, maintenance, raw material |
| Depreciation | No (non-cash) | Yes | Straight-line, from capex entries with a useful life |

Budget check: booked capex, plus the price of ordered equipment not yet booked, must be ≤ the budget.

## Legacy equipment

The old equipment may run **campaign 1** as a black box, with today's capacity (3,300 t per campaign) and today's staffing.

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

## Machines

- **(locked)** A machine can run only after its **lead time + 2 months** of setup and stress test (commissioning).
- Each machine moves through these steps:

  | Step | Round | Status from that round |
  |---|---|---|
  | Order | `ordered_round` | `on_order` |
  | Delivery | `ordered_round + ceil(lead time)` | `in_storage` (until installation starts) |
  | Installation starts | `install_start_round`. The default is the delivery round, and it must be the delivery round or later. | `commissioning` |
  | Operational | `install_start_round + ceil(commissioning)` | `operational` |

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
  - whether it is a critical machine
  - which Industry 4.5 requirements it contributes to

  Each number carries its own provenance.
- Placement rules:
  - A machine's ATEX rating must cover the zone it stands in.
  - A machine must fit under the building's clear height.
  - Lab instruments stand in an analysis lab zone.
- The utility demand of operational machines must not exceed the installed utility capacity.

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

Machines list the requirements they contribute to (`MachineSpec.industry45`). The rule that decides when a requirement is met is a TODO.

## Time

- **(locked)** 1 round = 1 month. Round 1 = January of year 1, and round 38 = February of year 4, so there are **38 rounds** in total.
- Round `r` is month `((r - 1) mod 12) + 1` of year `floor((r - 1) / 12) + 1`.
- **(locked)** There are three campaigns:

  | Campaign | Months | Rounds |
  |---|---|---|
  | 1 | Aug year 1 – Feb year 2 | 8–14 |
  | 2 | Aug year 2 – Feb year 3 | 20–26 |
  | 3 | Aug year 3 – Feb year 4 | 32–38 |

- A scenario's `start_date` sets the calendar year of round 1 and must be 1 January. Within a round, the simulator (phase 2) works at hour/day resolution, for example for germination holds.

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
| Operator | Blue collar | Runs the lines | Opex |

**(locked)** Two groups of roles are paid from different places:

- **Project roles** are paid from the capex budget: project manager, process engineer, automation/OT engineer, controller, data/ML developer, risk manager and consultants.
- **Operations roles** are paid from opex and count in cost per unit: maintenance manager, shift supervisors and operators.

## Random events

- **(locked)** The game includes random events: machine breakdowns, delayed deliveries and sickness.
- Probabilities and effects are a TODO (phase 2).

## Scoring

**(locked)** The score has three components:

1. **Cost per unit**, including depreciation: (opex + depreciation) ÷ tons of finished product, in EUR per ton.
2. **Tons per campaign**.
3. **Number of Industry 4.5 requirements met**, from 0 to 7.

## Data provenance

**(locked)** Every number in the model is tagged as either **source** (with a URL) or **estimate** (with a rationale). In the model this is a `Figure`:

```yaml
capacity_t_per_h: {value: 2.5, estimate: "Rationale for the number"}
budget_eur:       {value: 30000000, source: "SPEC.md#greenfield-and-budget"}
```

- Exactly one of `source` and `estimate` must be set.
- A `source` is an http(s) URL. Locked game rules use `SPEC.md#<section>`.
- An estimate that is a known placeholder contains `TODO` in its rationale. `FactoryState.open_estimates()` lists all of them.
- Assumptions that are not numbers carry the same tag as a `basis`, for example `GerminationHold.basis`.
- **Simulation state is not tagged**, because it is derived from tagged inputs. This covers:
  - the current round
  - order, installation, hire and removal rounds
  - tons in a lot
  - measured test results
  - consultant hours
  - ledger postings
  - hourly rates, which are copies of the locked rates and are validated against them

## Model validation rules

Loading a state fails if any of these is broken:

- At most 2 lines per process step. Each process step appears exactly once, and all process steps are present.
- Ids are unique, and every reference resolves (machine to spec, zone and line; buffer to zone; lot to line or buffer). Lines and buffers do not share ids.
- Booked capex plus ordered but unbooked equipment ≤ the capex budget.
- Each staff member's wage class and hourly rate match their role. Consultants have hours per month, and nobody else does.
- A machine's ATEX rating ≥ its zone's classification, and its height ≤ the building's clear height. Lab instruments are in an analysis lab.
- Legacy and new equipment never produce on the same step in the same round.
- A new machine in its step's legacy zone starts installation after the removal round. Every legacy line's zone exists.
- A machine's `install_start_round` is never before its delivery round and is only set on ordered machines.
- The utility demand of operational machines ≤ installed utility capacity.
- Nothing is ordered, hired or posted after the current round.
- Every `Figure` has exactly one source or estimate, and every legacy number is an estimate.

"Must be designed in" requirements, such as having an analysis lab, are **not** load-time validation. A fresh greenfield state is valid but incomplete. A design checklist will be added in a later phase.

## Open points (TODO)

- [ ] **Lots per campaign:** how many lots there are per campaign, and how lots relate to the 1–35 t arrival batches.
- [ ] **Raw material arrival:** when raw material arrives (schedule and distribution over the campaign).
- [ ] **Other tests:** which tests besides germination exist, with their durations and transitions.
- [ ] **Hiring and firing:** rules for hiring and firing (notice periods, recruitment lead time, limits).
- [ ] **Germination holds:** LAB must confirm that tests run in parallel and which transitions are tested.
- [ ] **Site measurements:** plot, building footprint, clear height, gates and zone areas are placeholders.
- [ ] **Seed spectrum:** size fractions and quality bounds per step, including the pellet size that fits the seed drills.
- [ ] **Legacy operation:**
  - Today's operators per shift for each step.
  - Which zone each legacy line occupies. All are placed in the production hall (`Z-PROD`) for now.
  - Legacy operating cost per ton (energy, maintenance) for cost per unit.
  - Whether the year-round legacy coating/packing lines may keep processing campaign-1 seed after February of year 2.
- [ ] **Industry 4.5 evaluation:** the exact rule for when each requirement counts as met, including the list of key parameters for requirement 4.
- [ ] **Random events:** probabilities and effects of breakdowns, delayed deliveries and sickness.
- [ ] **Scoring:** how the three score components are weighted or combined.
- [ ] **Depreciation:** useful lives per asset class, and whether project team costs are capitalised (depreciated) or left out of cost per unit.
- [ ] **Raw material cost:** the price per ton of raw seed for opex.
- [ ] **Storage of delivered machines:** a machine waiting between delivery and `install_start_round` takes no space now. It may later need to occupy (and pay for) warehouse space.
