/** A small manifest and round shaped like run 1 (B-MAIN with Z-PROD and Z-WH). */

import type { Derived, Element, Manifest, RoundFile, StepReport } from "@/lib/types";

const calendar = Array.from({ length: 38 }, (_, i) => {
  const round = i + 1;
  const month = (i % 12) + 1;
  const year = Math.floor(i / 12) + 1;
  const campaign = round >= 8 && round <= 14 ? 1 : round >= 20 && round <= 26 ? 2 : round >= 32 ? 3 : null;
  return { round, year, month, campaign };
});

const stages = [
  "cleaning_calibration",
  "grinding",
  "steeping",
  "pelleting",
  "coating",
  "packing",
  "palletizing",
] as const;

const machine = (
  id: string,
  stage: (typeof stages)[number],
  zone: string,
  w: number,
  d: number,
  h: number,
): Element => ({
  kind: "machine",
  id,
  spec_id: `SPEC-${id}`,
  category: "process",
  stage,
  zone_id: zone,
  line_id: `L-${id}`,
  width_m: w,
  depth_m: d,
  height_m: h,
  first_round: 4,
});

export const manifest: Manifest = {
  format_version: 1,
  run_id: "fixture",
  scenario: "greenfield_start",
  start_date: "2027-01-01",
  seed: 1,
  total_rounds: 38,
  rounds: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
  calendar,
  campaigns: [
    { campaign: 1, first_round: 8, last_round: 14 },
    { campaign: 2, first_round: 20, last_round: 26 },
    { campaign: 3, first_round: 32, last_round: 38 },
  ],
  build_windows: [
    { first_round: 1, last_round: 7 },
    { first_round: 15, last_round: 19 },
    { first_round: 27, last_round: 31 },
  ],
  legacy_removal_deadline_round: 19,
  plot: { width_m: 200, depth_m: 150 },
  exported_at: "2026-12-20T00:00:00+00:00",
  elements: [
    {
      kind: "building",
      id: "B-MAIN",
      existing: true,
      width_m: 120,
      depth_m: 60,
      ceiling_height_m: 10,
      first_round: 1,
    },
    {
      kind: "zone",
      id: "Z-PROD",
      name: "Production hall",
      zone_kind: "production",
      building_id: "B-MAIN",
      area_m2: 4800,
      first_round: 1,
    },
    {
      kind: "zone",
      id: "Z-WH",
      name: "Warehouse",
      zone_kind: "warehouse",
      building_id: "B-MAIN",
      area_m2: 2400,
      first_round: 1,
    },
    ...stages.map(
      (stage): Element => ({
        kind: "legacy",
        id: `legacy:${stage}`,
        stage,
        zone_id: "Z-PROD",
        first_round: 1,
      }),
    ),
    machine("M-CLN-1", "cleaning_calibration", "Z-PROD", 2.37, 3.888, 4.475),
    machine("M-GRV-1", "cleaning_calibration", "Z-PROD", 3.875, 2.1, 1.71),
    machine("M-GRD-1", "grinding", "Z-PROD", 0.84, 3.04, 2.28),
    machine("M-STP-1", "steeping", "Z-PROD", 5, 10, 5),
    machine("M-PEL-1", "pelleting", "Z-WH", 30, 15, 6),
    machine("M-PEL-2", "pelleting", "Z-WH", 30, 15, 6),
    machine("M-COAT-1", "coating", "Z-WH", 1.6, 1.0, 2.1),
    { kind: "utility", id: "U-PWR-1", utility_kind: "power", zone_id: null, first_round: 6 },
    { kind: "utility", id: "U-HEAT-1", utility_kind: "heat", zone_id: null, first_round: 8 },
  ],
};

const step = (stage: StepReport["stage"], tonsIn: number, tonsOut = tonsIn): StepReport => ({
  stage,
  equipment: "legacy",
  lines_running: 1,
  utilization: 0.5,
  lots_processed: 1,
  tons_in: tonsIn,
  tons_out: tonsOut,
  raw_t_out: tonsIn,
});

const flow: Derived["flow"] = [
  { stage: "raw_receipt", position: 0, has_lines: false, optional: false },
  { stage: "cleaning_calibration", position: 2, has_lines: true, optional: false },
  { stage: "grinding", position: 3, has_lines: true, optional: false },
  { stage: "steeping", position: 5, has_lines: true, optional: true },
  { stage: "pelleting", position: 7, has_lines: true, optional: false },
  { stage: "storage", position: 8, has_lines: false, optional: false },
  { stage: "coating", position: 9, has_lines: true, optional: false },
  { stage: "packing", position: 10, has_lines: true, optional: false },
  { stage: "palletizing", position: 11, has_lines: true, optional: false },
  { stage: "shipping", position: 12, has_lines: false, optional: false },
];

/** Round 10 of run 1: campaign, cleaning is the bottleneck, all legacy. */
export function round10(): RoundFile {
  return {
    format_version: 1,
    run_id: "fixture",
    round: 10,
    year: 1,
    month: 10,
    campaign: 1,
    record: { mode: "full", cost_usd: 3.08, reserve_eur: null, free_after_reserve_eur: null },
    log_md: "# Månedslog: runde 10\n\nintro\n\n## Kort fortalt\n\nTekst.\n\n## Beslutninger\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
    derived: {
      machines: [],
      legacy: stages.map((stage) => ({
        id: `legacy:${stage}`,
        stage,
        zone_id: "Z-PROD",
        removal_round: 15,
        status: "running" as const,
      })),
      buildings: [{ id: "B-MAIN", status: "existing", ready_round: 1 }],
      buffers: [],
      utility_units: [],
      flow,
    },
    report: {
      round: 10,
      campaign: 1,
      raw_arrived_t: 900,
      campaign_tons_raw: 527,
      steps: [
        step("cleaning_calibration", 729),
        step("grinding", 608),
        step("steeping", 135, 130),
        step("pelleting", 527),
        step("coating", 909),
        step("packing", 909),
        step("palletizing", 909),
      ],
      bottleneck: "cleaning_calibration",
      economics: {
        opex_eur: 1,
        capex_eur: 0,
        capex_spent_eur: 0,
        capex_budget_remaining_eur: 28_700_000,
        committed_capex_eur: 9_000_000,
        tons_sold: 0,
        units_sold: 0,
        cost_per_unit_eur: 1.1,
      },
      events: [],
      accepted_decisions: [],
      rejected_decisions: [],
      industry45: [],
      industry45_met: 0,
    },
    state: {
      scenario: "greenfield_start",
      current_round: 11,
      site: { zones: [] },
      process_steps: [],
      machine_catalog: [],
      machines: [],
      buffers: [],
      utilities: { units: [] },
    },
  };
}

/** The fixture with a warehouse far too small for what the team put in it (like run 2):
 * eight 12 m silos and six utility units ordered in rounds 11-24 into Z-WH, a
 * condition-monitoring kit on M-PEL-1 and a gateway for M-PEL-1's line in Z-PROD. */
export function crowded(): Manifest {
  const silos: Element[] = Array.from({ length: 8 }, (_, i) => ({
    kind: "buffer",
    id: `BUF-${String(i + 1).padStart(2, "0")}`,
    buffer_kind: "silo",
    zone_id: "Z-WH",
    capacity_t: 600,
    from_stage: i === 0 ? "pelleting" : null,
    to_stage: i === 0 ? "coating" : null,
    size_m: [11.8, 11.8, 8.5],
    size_basis: "display",
    first_round: 11 + 2 * i,
  }));
  const units: Element[] = Array.from({ length: 6 }, (_, i) => ({
    kind: "utility",
    id: `U-EXT-${i + 1}`,
    utility_kind: "extraction",
    zone_id: "Z-WH",
    size_m: [7, 4, 8],
    size_basis: "display",
    first_round: 12 + 2 * i,
  }));
  const small = (id: string, zone: string, extra: Partial<Extract<Element, { kind: "machine" }>>): Element => ({
    kind: "machine",
    id,
    spec_id: `SPEC-${id}`,
    category: "other",
    stage: null,
    zone_id: zone,
    line_id: null,
    width_m: 0.21,
    depth_m: 0.18,
    height_m: 0.08,
    first_round: 15,
    ...extra,
  });
  return {
    ...manifest,
    run_id: "crowded",
    elements: [
      ...manifest.elements,
      ...silos,
      ...units,
      small("M-CMK-PEL-1", "Z-WH", { monitors: "M-PEL-1" }),
      small("M-NODE-PEL-1", "Z-PROD", { line_id: "L-M-PEL-1", stage: "pelleting", width_m: 0.6, depth_m: 0.3, height_m: 0.8 }),
    ],
  };
}

/** A round of the crowded plant: the new pelleting lines and the coater run, everything
 * stands (the silos ready), the rest is legacy. */
export function crowdedRound(m: Manifest): RoundFile {
  const data = round10();
  const machines = m.elements.filter((e) => e.kind === "machine");
  data.derived.machines = machines.map((e) => ({
    id: e.id,
    status: "operational" as const,
    down: false,
    delivery_round: 5,
    install_round: 5,
    ready_round: 7,
    short_of: [],
  }));
  data.derived.buffers = m.elements
    .filter((e) => e.kind === "buffer")
    .map((e) => ({ id: e.id, status: "ready" as const, ready_round: 20 }));
  data.derived.utility_units = m.elements
    .filter((e) => e.kind === "utility")
    .map((e) => ({ id: e.id, status: "operational" as const, delivery_round: 5, ready_round: 7 }));
  data.report.steps = data.report.steps.map((s) =>
    s.stage === "pelleting" || s.stage === "coating" ? { ...s, equipment: "new", lines_running: s.stage === "pelleting" ? 2 : 1 } : s,
  );
  data.state.process_steps = [
    { stage: "pelleting", lines: [{ id: "L-M-PEL-1" }, { id: "L-M-PEL-2" }], legacy: null },
    { stage: "coating", lines: [{ id: "L-M-COAT-1" }], legacy: null },
  ];
  return data;
}
