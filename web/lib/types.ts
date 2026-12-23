/**
 * The files written by `ubs-sim export-web` (sim/src/ubs_sim/export_web.py).
 * Only the parts the GUI reads are typed; the state and report carry more.
 */

export type FlowStage =
  | "raw_receipt"
  | "pre_cleaning"
  | "cleaning_calibration"
  | "grinding"
  | "optical_sorting"
  | "steeping"
  | "priming"
  | "pelleting"
  | "storage"
  | "coating"
  | "packing"
  | "palletizing"
  | "shipping";

export type MachineStatus =
  | "planned"
  | "on_order"
  | "in_storage"
  | "commissioning"
  | "waiting_for_utilities"
  | "operational";

export type LegacyStatus = "running" | "removing" | "removed";
export type BuildingStatus = "existing" | "planned" | "under_construction" | "ready";
export type BufferStatus = "planned" | "on_order" | "ready";
export type UtilityStatus = "planned" | "on_order" | "commissioning" | "operational";

/** A number with provenance: a source (URL or SPEC.md#anchor) or an estimate. */
export interface Figure {
  value: number;
  source?: string;
  estimate?: string;
  confidence?: "low" | "medium" | "high";
  interval?: [number, number];
}

// ------------------------------------------------------------------ index and manifest

/** What made a run (the export's `run_kind`): the real agent team, the agents with the
 * mock LLM, a scripted plan, or the simulator alone (a demo). Older exports have none. */
export type RunKind = "agents" | "mock" | "scripted" | "sim";

export interface RunIndexEntry {
  run_id: string;
  scenario: string;
  kind?: RunKind;
  rounds: number[];
  exported_at: string;
}

export interface RunIndex {
  format_version: number;
  runs: RunIndexEntry[];
}

/** An element's size (width x depth x height, m) from the export: the spec's for a
 * machine, a display size otherwise. Older exports have none (see layout.ts). */
export interface Sized {
  size_m?: [number, number, number];
  size_basis?: "spec" | "display";
}

export interface CalendarRound {
  round: number;
  year: number;
  month: number;
  campaign: number | null;
}

export interface Window {
  first_round: number;
  last_round: number;
}

export interface BuildingElement {
  kind: "building";
  id: string;
  existing: boolean;
  width_m: number;
  depth_m: number;
  ceiling_height_m: number;
  first_round: number;
}

export interface ZoneElement {
  kind: "zone";
  id: string;
  name: string;
  zone_kind: string;
  building_id: string;
  area_m2: number;
  first_round: number;
}

export interface LegacyElement extends Sized {
  kind: "legacy";
  id: string;
  stage: FlowStage;
  zone_id: string;
  first_round: number;
}

export interface MachineElement extends Sized {
  kind: "machine";
  id: string;
  spec_id: string;
  category: string;
  stage: FlowStage | null;
  zone_id: string;
  line_id: string | null;
  width_m: number;
  depth_m: number;
  height_m: number;
  /** A condition-monitoring kit: the machine it monitors. */
  monitors?: string | null;
  first_round: number;
}

export interface BufferElement extends Sized {
  kind: "buffer";
  id: string;
  buffer_kind: string;
  zone_id: string;
  capacity_t: number;
  from_stage: FlowStage | null;
  to_stage: FlowStage | null;
  first_round: number;
}

export interface UtilityElement extends Sized {
  kind: "utility";
  id: string;
  utility_kind: "heat" | "power" | "compressed_air" | "extraction";
  zone_id: string | null;
  first_round: number;
}

export type Element =
  | BuildingElement
  | ZoneElement
  | LegacyElement
  | MachineElement
  | BufferElement
  | UtilityElement;

/** An element that stands in the plant as an object (not a building or a zone). */
export type PlacedElement = LegacyElement | MachineElement | BufferElement | UtilityElement;

export interface Manifest {
  format_version: number;
  run_id: string;
  scenario: string;
  start_date: string;
  seed: number;
  total_rounds: number;
  rounds: number[];
  calendar: CalendarRound[];
  campaigns: (Window & { campaign: number })[];
  build_windows: Window[];
  legacy_removal_deadline_round: number;
  plot: { width_m: number; depth_m: number };
  kind?: RunKind;
  elements: Element[];
  /** The export's space check (the simulator has none); older exports have none. */
  space_warnings?: SpaceWarning[];
  exported_at: string;
  /** Rounds with a decision log (decisions.json); empty when the run has none. */
  decision_log_rounds?: number[];
}

/** A zone whose equipment needs more floor than it has, or line equipment standing in
 * another zone than its line (`space_check` in export_web.py). */
export type SpaceWarning =
  | {
      kind: "zone_full";
      zone_id: string;
      area_m2: number;
      first_round: number;
      first_need_m2: number;
      worst_round: number;
      need_m2: number;
      elements: string[];
    }
  | {
      kind: "away_from_line";
      id: string;
      zone_id: string;
      line_id: string | null;
      hosts: string[];
      host_zones: string[];
    };

// ------------------------------------------------------------------ round file

export interface DerivedMachine {
  id: string;
  status: MachineStatus;
  down: boolean;
  delivery_round: number | null;
  install_round: number | null;
  ready_round: number | null;
  short_of: string[];
}

export interface Derived {
  machines: DerivedMachine[];
  legacy: {
    id: string;
    stage: FlowStage;
    zone_id: string;
    removal_round: number | null;
    status: LegacyStatus;
  }[];
  buildings: { id: string; status: BuildingStatus; ready_round: number | null }[];
  /** The campaign year's cost per unit so far (its rounds up to this one); null before
   * the first campaign year, and in exports from before 23 December 2026. */
  campaign_year?: {
    campaign: number;
    from_round: number;
    to_round: number;
    cost_per_unit_eur: number | null;
    units_sold: number;
  } | null;
  buffers: { id: string; status: BufferStatus; ready_round: number | null }[];
  utility_units: {
    id: string;
    status: UtilityStatus;
    delivery_round: number | null;
    ready_round: number | null;
  }[];
  flow: { stage: FlowStage; position: number; has_lines: boolean; optional: boolean }[];
}

export interface StepReport {
  stage: FlowStage;
  equipment: "legacy" | "new" | "none";
  lines_running: number;
  utilization: number;
  lots_processed: number;
  tons_in: number;
  tons_out: number;
  raw_t_out: number;
}

export interface SimEvent {
  kind: string;
  at: string | null;
  subject: string;
  detail: string;
}

export interface DecisionOutcome {
  index: number;
  action: string | null;
  detail: string;
}

export interface RoundReport {
  round: number;
  campaign: number | null;
  raw_arrived_t: number;
  campaign_tons_raw: number;
  steps: StepReport[];
  bottleneck: FlowStage | null;
  economics: {
    opex_eur: number;
    capex_eur: number;
    capex_spent_eur: number;
    capex_budget_remaining_eur: number;
    committed_capex_eur: number;
    tons_sold: number;
    units_sold: number;
    cost_per_unit_eur: number | null;
  };
  events: SimEvent[];
  accepted_decisions: DecisionOutcome[];
  rejected_decisions: DecisionOutcome[];
  industry45: { requirement: string; met: boolean; reason: string }[];
  industry45_met: number;
}

export interface MachineSpec {
  id: string;
  model: string;
  manufacturer: string;
  category: string;
  stage: FlowStage | null;
  capacity_t_per_h?: Figure | null;
  power_kw: Figure;
  heat_kw?: Figure | null;
  compressed_air_nm3_per_h?: Figure | null;
  extraction_m3_per_h?: Figure | null;
  atex_rating: string;
  width_m: Figure;
  depth_m: Figure;
  height_m: Figure;
  price_eur: Figure;
  lead_time_months: Figure;
  commissioning_months: Figure;
  maintenance_eur_per_year: Figure;
  useful_life_years: Figure;
}

export interface Machine {
  id: string;
  spec_id: string;
  zone_id: string;
  line_id: string | null;
  ordered_round: number | null;
  install_start_round: number | null;
  delay_rounds: number;
}

export interface LegacyLine {
  zone_id: string;
  capacity_t_per_campaign: Figure;
  operators_per_shift: Figure;
  removal_round: number | null;
}

export interface UtilityUnit {
  id: string;
  kind: string;
  description: string;
  capacity: Figure;
  price_eur: Figure;
  lead_time_months: Figure;
  commissioning_months: Figure;
  useful_life_years: Figure;
  maintenance_eur_per_year?: Figure | null;
  zone_id: string | null;
  ordered_round: number | null;
}

export interface Buffer {
  id: string;
  name?: string | null;
  kind: string;
  capacity_t: Figure;
  zone_id: string;
  from_stage: FlowStage | null;
  to_stage: FlowStage | null;
  price_eur?: Figure | null;
  lead_time_months?: Figure | null;
  ordered_round: number | null;
}

export interface FactoryState {
  scenario: string;
  current_round: number;
  site: {
    zones: { id: string; name: string; kind: string; building_id: string; area_m2: Figure }[];
  };
  process_steps: { stage: FlowStage; lines: { id: string }[]; legacy: LegacyLine | null }[];
  machine_catalog: MachineSpec[];
  machines: Machine[];
  buffers: Buffer[];
  utilities: { units: UtilityUnit[] };
}

export interface RoundFile {
  format_version: number;
  run_id: string;
  round: number;
  year: number;
  month: number;
  campaign: number | null;
  record: {
    mode: "full" | "light" | null;
    cost_usd: number | null;
    reserve_eur: number | null;
    free_after_reserve_eur: number | null;
  };
  derived: Derived;
  log_md: string | null;
  report: RoundReport;
  state: FactoryState;
}
