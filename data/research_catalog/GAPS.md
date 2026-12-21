# Gaps in the research catalog

What the catalog still lacks per step, and why. Written 21 December 2026 after a research round in a Claude Code session (outside a run: the entries have `run_id: manual-2026-12-21`, `agent_id: claude-code`). Every figure in an entry is copied from its page; the comparisons with the legacy lines in the entries' notes use the model's calibrated net rate (SPEC.md#calibration): about 0.99 harvested t/h for cleaning to pelleting and about 0.55 t/h for coating, packing and palletizing.

Common to all steps: capacities are given for wheat, grass seed or rapeseed, never for sugar beet seed. Sugar beet seed is lighter and bulkier, so its rate on the same machine is lower, by an amount no page gives.

| Step | In the catalog | Missing, and why | Question for UBS |
|---|---|---|---|
| Pre-cleaning | Cimbria Delta 132.1 (5-6 t/h on grass seed, rapeseed), Cimbria VA 900 drum scalper, Westrup AS-1000/-1500 | No Petkus pre-cleaner datasheet was found. | - |
| Cleaning and calibration | Cimbria Delta, Petkus K and G, Cimbria GA 310, Westrup S-600, SPH CCM-4900 calibrator (pilot, up to 60 kg/h), Westrup LA-BG belt grader (lab) | An industrial size grader (calibrator) with a capacity on sugar beet seed: the public calibrators are small-lot machines. | Q-006 |
| Optical sorting | Bühler SORTEX A/B (dimensions, air, power; up to 40 t/h for A MultiVision), Cimbria SEA.CX (0.5-7 chutes) | A throughput on sugar beet seed: Bühler's brochure shows a sugar beet example, but its figures could not be tied to the crop. No Satake data found. | - |
| Grinding (polishing) | SPH CPM brushing machines (20-500 kg/h), MMCTECH friction polishers (6-7 t/h on beans and corn), Forsberg huller | A machine for grinding sugar beet seed (abrading the fruit) with t/h and kW. These are built for or by seed companies and not marketed with data. | Q-033 |
| Steeping and priming | SPH VLM (up to 60 kg seed per batch) and VDS (12 drums of 42 l), Hoopman BioPrime (100 l per batch) | Anything beyond laboratory or pilot scale: industrial steeping and priming of sugar beet seed are the seed companies' own processes. No batch time, so no t/h. | Q-032 (and Q-016) |
| Pelleting incl. drying | SPH PRM/PPM (pellets per batch, vegetable seed), KRT 4RD lines, Petkus MultiCoater CM (coating and pelleting; KWS quoted), NoroGard R800, Cimbria Centricoater (5-10 min per pelleting batch), dryers (SPH, Hoopman, Petkus belt dryer, Cimbria jog conveyor dryer) | A pelleting rate for sugar beet seed (kg/h or units/h), the mass gained, and dryer capacity and heat per ton. Lines are engineered per project and recipes are proprietary; suppliers quote per project. | Q-031 (and Q-006, Q-003, Q-011) |
| Coating | Cimbria Centricoater CC, Petkus MultiCoater CM, NoroGard R800, Satec (no data) | Rates on pelleted beet seed (all are on wheat). | - |
| Packing | Concetti, Premier Tech Chronos, DATA Count S 660 counter | A counting and packing rate for units of 100,000 pelleted seeds: the counter page gives seed sizes only. | Q-013 |
| Palletizing | Premier Tech RPF-4111, FANUC M-410iC/110, KUKA KR QUANTEC PA | Nothing critical. | - |
| Silos and buffers | AGI FRAME FH hopper silos (56-1,000 m3), Symaga hopper silos, Kongskilde conveyors | The bulk density of pelleted sugar beet seed for sizing (silo tons assume cereals at 780 kg/m3), and gentle discharge for pellets. | - |
| Sampling and division | Seedburo Boerner divider, Retsch RT riffle splitters | An inline automatic sampler: Pfeuffer's pages refused automated fetching. | - |
| Laboratory | KUBTEC XSEED and XPERT 20 (2D X-ray), VideometerLab and SeedLab (multispectral) | CT for seeds: no seed-specific CT was found, and the Rigaku CT Lab HX specifications could not be read verbatim, so they are not in the catalog. Germination cabinets are not covered. | - |
| Transformer | ETENZ compact substations, Siemens GEAFOL Neo (a 2,000 kVA rectifier transformer, one order's data) | A standard 1.6 MVA distribution transformer datasheet: the Schneider Trihal catalogue refused automated fetching, and its product page gives only the rating. | - |
| Boiler and heat pump | Viessmann Vitoplex, Andrews Sykes 1,500 kW boiler, Carrier 61CW-Z (410-735 kW to 90 °C), enerblue HP90 (CO2, up to about 138 kW to 90 °C) | The dryers' heat demand, to size either. | Q-031 |
| Compressor | Kaeser ASK, Atlas Copco GA 15-30 | Nothing critical. | - |
| ATEX extraction | Nederman MJB, MJC, FMC; Donaldson Downflo Oval (ATEX 2D/3D, up to ST2) | Camfil Gold Series data (the document link served an empty finder). The dust classes of the pelleting powders. | Q-017 |

Sites that refuse automated fetching (HTTP 403): agriexpo.online (and its PDF viewer), directindustry.com, environmental-expert.com. Several PDFs had no text for the fetch tool; their text was extracted locally with pypdf and checked by hand.
