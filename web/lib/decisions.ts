/**
 * The decision log (decisions.json, written by `ubs-sim export-web` from the agents'
 * db/decision_log.jsonl): its types, the feed it shows as, what each item is about, and
 * the filters. Pure functions, so they are tested without a browser.
 *
 * Every agent text is `{original, translated}`: the agent's own words (English) and the
 * month log's translation (Danish) where it has one.
 */

import { STAGE_LABEL, UTILITY_LABEL, zoneName } from "./labels";
import type { Figure, FlowStage, Manifest, PlacedElement, ZoneElement } from "./types";

// ------------------------------------------------------------------ the file

export interface LogText {
  original: string;
  translated: string | null;
}

export type Payload = Record<string, unknown>;

export interface ControllerView {
  approve: boolean;
  reason: LogText;
}

export interface SteeringAnswer {
  answer: "approve" | "reject";
  reason: string;
  /** No answer within --steer-timeout: the controller's rejection stood. */
  timed_out?: boolean;
}

export interface AlternativeEntry {
  option: LogText;
  why_not: LogText;
}

export interface AssumptionEntry {
  assumption: LogText;
  would_change_if: LogText;
}

interface Choices {
  price: Figure | null;
  steering: SteeringAnswer | null;
  alternatives: AlternativeEntry[];
  key_assumption: AssumptionEntry | null;
}

export interface DecisionEntry extends Choices {
  seq: number;
  action: string;
  payload: Payload;
  proposed_by: string[];
  detail: string | null;
  rationale: LogText;
  controller: ControllerView | null;
}

export type RejectedBy = "project_manager" | "controller" | "validation" | "simulator";

export interface ProposalEntry {
  ref: string;
  title: string;
  rationale: string;
  decisions: Payload[];
  est_cost_eur: number | null;
}

export interface RejectionEntry extends Choices {
  seq: number;
  by: RejectedBy;
  action: string | null;
  payload: Payload;
  proposed_by: string[];
  reason: LogText;
  proposal: ProposalEntry | null;
}

export interface SteeringEntry {
  key: string | null;
  payload: Payload;
  project_manager: LogText;
  controller: LogText;
  deadline: Record<string, unknown> | null;
  commitment_eur: number | null;
  reserve_eur: number | null;
  free_after_reserve_eur: number | null;
  answer: "approve" | "reject" | null;
  reason: string;
  /** No answer within --steer-timeout: the controller's rejection stood. */
  timed_out?: boolean;
}

/** The steering committee's verdict in Danish; a question that ran out of time says so. */
export function steeringVerdict(s: { answer: "approve" | "reject" | null; timed_out?: boolean }): string {
  if (s.timed_out) return "tidsgrænsen udløb";
  return s.answer === "approve" ? "godkendt" : s.answer === "reject" ? "afvist" : "ikke forelagt";
}

export interface DisagreementEntry {
  index: number;
  topic: LogText;
  positions: { agent: string; position: LogText }[];
  outcome: LogText;
  winner: string | null;
  why: LogText;
}

export interface ResearchEntry {
  task_id: string;
  agent: string;
  stage: string | null;
  for_order: string | null;
  equipment: boolean;
  status: string;
  what: LogText;
  why: LogText;
  result: LogText;
  queries: string[];
  sources: { url: string; title: string | null }[];
}

export interface EstimateEntry {
  name: string;
  value: number;
  unit: string | null;
  interval: [number, number] | null;
  confidence: "low" | "medium" | "high" | null;
  rationale: LogText;
  agent: string;
}

export interface SourceEntry {
  url: string;
  title: string | null;
  uses: { used_for: string; agent: string; value: number | null; unit: string | null }[];
}

export interface UbsQuestionEntry {
  id: string | null;
  new: boolean;
  question: LogText;
  estimate: LogText;
  affects: string[];
}

export interface ReviewEntry {
  expected: LogText;
  happened: LogText;
  assumptions: LogText;
  adjust: LogText;
}

export interface RetroEntry {
  campaign: number;
  round: number;
  file: string;
  went_well: LogText[];
  do_differently: LogText[];
  learned: LogText[];
  /** Per list and point: numbers more than 10 % from the simulator's campaign overview. */
  flags?: Partial<Record<"went_well" | "do_differently" | "learned", string[][]>>;
}

/** A retro point's numbers that deviate from the simulator, in Danish; null if none. */
export function retroFlag(r: RetroEntry, key: "went_well" | "do_differently" | "learned", i: number): string | null {
  const found = r.flags?.[key]?.[i] ?? [];
  if (!found.length) return null;
  return `Afviger fra simulatoren: ${found.map((f) => f.replace("overview:", "overblikket:")).join("; ")}`;
}

/** A reserve the controller holds after the round for an order at an estimated price. */
export interface ReserveEntry {
  kind: string; // machine, buffer, building or utility
  id: string;
  price_eur: number;
  confidence: string;
  share: number;
  reserve_eur: number;
}

export interface RoundLog {
  format_version: number;
  round: number;
  language: string;
  mode: string | null;
  mode_reason: string | null;
  cost_usd: number | null;
  summary: string | null;
  last_round_review: ReviewEntry | null;
  decisions: DecisionEntry[];
  rejections: RejectionEntry[];
  steering: SteeringEntry[];
  disagreements: DisagreementEntry[];
  research: ResearchEntry[];
  estimates: EstimateEntry[];
  sources: SourceEntry[];
  ubs_questions: UbsQuestionEntry[];
  retro: RetroEntry | null;
  reserves?: ReserveEntry[]; // absent in rows saved before the log kept them
}

export interface DecisionLogFile {
  format_version: number;
  run_id: string;
  rounds: RoundLog[];
}

// ------------------------------------------------------------------ texts

/** The text in the log's language where there is one, else the agent's own words. */
export function text(t: LogText | null | undefined): string {
  if (!t) return "";
  return t.translated ?? t.original;
}

// Words common in Danish and absent from English ("at", "er", "en" are both).
const DANISH_LETTERS = /[æøåÆØÅ]/;
const DANISH_WORDS = /\b(og|ikke|til|med|af|der|det|skal|blev|som|eller|fordi|hvis|kan|ingen)\b/gi;

function looksDanish(s: string): boolean {
  return DANISH_LETTERS.test(s) || (s.match(DANISH_WORDS)?.length ?? 0) >= 2;
}

/** True when only the agent's English words exist (shown marked as English). An agent
 * that wrote in Danish (it does, now and then) is not marked. */
export function untranslated(t: LogText | null | undefined, language = "da"): boolean {
  if (!t || t.translated || language !== "da" || !t.original) return false;
  return !looksDanish(t.original);
}

export const ACTION_LABEL: Record<string, string> = {
  add_machine_spec: "Specifikation",
  add_line: "Linje",
  order_machine: "Bestilling",
  set_install_start: "Installationsstart",
  schedule_removal: "Fjernelse",
  set_intake_cutoff: "Indtagsstop",
  add_buffer: "Buffer",
  add_zone: "Zone",
  add_building: "Bygning",
  order_utility_unit: "Forsyning",
  hire: "Ansættelse",
  fire: "Fratrædelse",
  add_process_step: "Nyt procestrin",
  remove_process_step: "Procestrin fjernet",
};

export const ROLE_LABEL: Record<string, string> = {
  project_manager: "projektleder",
  process_engineer: "procesingeniør",
  automation_ot_engineer: "automations- og OT-ingeniør",
  controller: "controller",
  data_ml_developer: "data- og ML-udvikler",
  maintenance_manager: "vedligeholdelseschef",
  risk_manager: "risikoansvarlig",
  shift_supervisor: "skiftleder",
  consultant: "konsulent",
  operator: "operatør",
};

/** The team's staff ids by their prefix (the scenario's S-PM, S-PE, ...). */
const AGENT_PREFIX: [string, string][] = [
  ["S-PM", "Projektleder"],
  ["S-PE", "Procesingeniør"],
  ["S-OT", "Automation og OT"],
  ["S-CTRL", "Controller"],
  ["S-RISK", "Risikoansvarlig"],
  ["S-DATA", "Data og ML"],
  ["S-MAINT", "Vedligehold"],
  ["S-CONS", "Konsulent"],
];

export function agentLabel(agent: string): string | null {
  return AGENT_PREFIX.find(([prefix]) => agent === prefix || agent.startsWith(`${prefix}-`))?.[1] ?? null;
}

// A proposal ref's agent and number at its start; models now and then add text after it.
const REF = /^\s*([^/\s(]+)\s*(?:\/\s*(P\d+)('*))?/i;

/** A proposal ref in its parts: "S-OT/P2 (U-EXT-2)" -> S-OT, P2 and the note
 * "(U-EXT-2)"; a bare staff id ("S-PM") has no proposal. */
export function parseRef(ref: string): { agent: string; proposal: string | null; ref: string; note: string | null } {
  const m = REF.exec(ref);
  if (!m) return { agent: ref.trim(), proposal: null, ref: ref.trim(), note: null };
  const agent = m[1]!.toUpperCase();
  const proposal = m[2] ? `${m[2].toUpperCase()}${m[3] ?? ""}` : null;
  const note = ref.slice(m[0].length).trim() || null;
  return { agent, proposal, ref: proposal ? `${agent}/${proposal}` : agent, note };
}

/** "S-PE/P1 (orders M-CLN-1/2)" -> "S-PE". */
export function agentOf(ref: string): string {
  return parseRef(ref).agent;
}

/** "S-PE/P1 (orders M-CLN-1/2)" -> "P1"; null for a bare staff id. */
export function proposalOf(ref: string): string | null {
  return parseRef(ref).proposal;
}

/** The ref without any text after it: "S-OT/P2 (U-EXT-2)" -> "S-OT/P2". */
export function canonicalRef(ref: string): string {
  return parseRef(ref).ref;
}

export const REJECTED_BY: Record<RejectedBy, string> = {
  project_manager: "projektlederen",
  controller: "controlleren",
  validation: "valideringen",
  simulator: "simulatoren",
};

export const RESEARCH_STATUS: Record<string, string> = {
  found: "fundet",
  partial: "delvist",
  nothing_found: "intet fundet",
  not_done: "ikke udført",
};

export const CONFIDENCE: Record<string, string> = { low: "lav", medium: "middel", high: "høj" };

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function obj(value: unknown): Payload {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Payload) : {};
}

function stageName(value: unknown): string {
  return STAGE_LABEL[value as FlowStage]?.toLowerCase() ?? str(value);
}

function figureValue(value: unknown): number | null {
  const v = obj(value).value;
  return typeof v === "number" ? v : null;
}

const nf = new Intl.NumberFormat("da-DK", { maximumFractionDigits: 2 });

/** What a decision does, in Danish, from its action and payload. */
export function whatText(action: string | null, payload: Payload, manifest?: Manifest): string {
  const zones = manifest?.elements.filter((e): e is ZoneElement => e.kind === "zone") ?? [];
  const zone = (id: unknown) => {
    const z = zones.find((x) => x.id === id);
    return z ? zoneName(z, zones).toLowerCase() : str(id);
  };
  switch (action) {
    case "add_machine_spec": {
      const spec = obj(payload.spec);
      return `Specifikation ${str(spec.id)}: ${str(spec.model)}`.trim();
    }
    case "add_line": {
      const line = obj(payload.line);
      return `Linje ${str(line.id)} til ${stageName(payload.stage)}`;
    }
    case "order_machine": {
      const line = payload.line_id ? ` på linje ${str(payload.line_id)}` : "";
      return `Bestil ${str(payload.machine_id)} (${str(payload.spec_id)}) i ${zone(payload.zone_id)}${line}`;
    }
    case "set_install_start":
      return `Installation af ${str(payload.machine_id)} fra runde ${payload.install_start_round}`;
    case "schedule_removal":
      return `Fjern den eksisterende linje til ${stageName(payload.stage)} i runde ${payload.removal_round}`;
    case "set_intake_cutoff":
      return `Indtagsstop ${payload.days_before_end} dage før kampagne ${payload.campaign} slutter`;
    case "add_buffer": {
      const buf = obj(payload.buffer);
      const cap = figureValue(buf.capacity_t);
      return `Buffer ${str(buf.id)}${cap !== null ? ` på ${nf.format(cap)} t` : ""}`;
    }
    case "add_zone":
      return `Ny zone ${str(obj(payload.zone).id)}`;
    case "add_building":
      return `Ny bygning ${str(obj(payload.building).id)}`;
    case "order_utility_unit": {
      const unit = obj(payload.unit);
      const kind = UTILITY_LABEL[str(unit.kind)] ?? str(unit.kind);
      return `Bestil ${kind.toLowerCase()} ${str(unit.id)}`.trim();
    }
    case "hire": {
      const role = ROLE_LABEL[str(payload.role)] ?? str(payload.role);
      return `Ansæt ${str(payload.staff_id)} som ${role}`;
    }
    case "fire":
      return `${str(payload.staff_id)} fratræder`;
    case "add_process_step":
      return `Nyt procestrin: ${stageName(payload.stage)}${payload.after ? ` efter ${stageName(payload.after)}` : ""}`;
    case "remove_process_step":
      return `Procestrinnet ${stageName(payload.stage)} fjernes`;
    default:
      return action ?? "";
  }
}

// ------------------------------------------------------------------ numbers in a payload

const FIGURE_LABEL: Record<string, string> = {
  price_eur: "Pris",
  capacity_t_per_h: "Kapacitet",
  capacity: "Kapacitet",
  capacity_t: "Kapacitet",
  power_kw: "El",
  heat_kw: "Varme",
  compressed_air_nm3_per_h: "Trykluft",
  extraction_m3_per_h: "Udsugning",
  lead_time_months: "Leveringstid",
  commissioning_months: "Idriftsættelse",
  maintenance_eur_per_year: "Vedligehold",
  useful_life_years: "Levetid",
  width_m: "Bredde",
  depth_m: "Dybde",
  height_m: "Højde",
  operators_per_shift: "Operatører pr. skift",
  availability: "Tilgængelighed",
  performance: "Ydelse",
  quality: "Kvalitet",
  mtbf_h: "MTBF",
  mttr_h: "MTTR",
};

const FIGURE_UNIT: Record<string, string> = {
  price_eur: "EUR",
  capacity_t_per_h: "t/h",
  capacity_t: "t",
  power_kw: "kW",
  heat_kw: "kW",
  compressed_air_nm3_per_h: "Nm³/h",
  extraction_m3_per_h: "m³/h",
  lead_time_months: "mdr.",
  commissioning_months: "mdr.",
  maintenance_eur_per_year: "EUR/år",
  useful_life_years: "år",
  width_m: "m",
  depth_m: "m",
  height_m: "m",
};

export interface PayloadFigure {
  key: string;
  label: string;
  unit?: string;
  figure: Figure;
}

function isFigure(value: unknown): value is Figure {
  const o = obj(value);
  return typeof o.value === "number" && (typeof o.source === "string" || typeof o.estimate === "string");
}

/** Every number in a decision with its provenance (a source or an estimate). */
/** A figure's name for people: a decision's field path ("spec.price_eur") becomes its
 * Danish label ("Pris (spec)"); a name the agents wrote stays as it is. */
export function figureName(name: string): { label: string; translated: boolean; unit?: string } {
  if (!/^[a-z0-9_]+(\.[a-z0-9_]+)*$/.test(name)) return { label: name, translated: false };
  const parts = name.split(".");
  const field = parts[parts.length - 1]!;
  const label = FIGURE_LABEL[field] ?? field.replace(/_/g, " ");
  const owner = parts.length > 1 ? OWNER_LABEL[parts[0]!] ?? parts[0] : null;
  return { label: owner ? `${label} (${owner})` : label, translated: true, unit: FIGURE_UNIT[field] };
}

const OWNER_LABEL: Record<string, string> = {
  spec: "spec",
  line: "linje",
  unit: "forsyning",
  buffer: "buffer",
  building: "bygning",
  oee: "OEE",
};

export function payloadFigures(payload: Payload): PayloadFigure[] {
  const out: PayloadFigure[] = [];
  const walk = (value: unknown, key: string) => {
    if (isFigure(value)) {
      out.push({ key, label: FIGURE_LABEL[key] ?? key.replace(/_/g, " "), unit: FIGURE_UNIT[key], figure: value });
      return;
    }
    if (Array.isArray(value)) value.forEach((v) => walk(v, key));
    else if (value && typeof value === "object") {
      for (const [k, v] of Object.entries(value)) walk(v, k);
    }
  };
  walk(payload, "");
  return out;
}

// ------------------------------------------------------------------ the feed

export type FeedItem =
  | { kind: "review"; key: string; round: number; review: ReviewEntry }
  | { kind: "retro"; key: string; round: number; retro: RetroEntry }
  | { kind: "decision"; key: string; round: number; entry: DecisionEntry }
  | { kind: "rejection"; key: string; round: number; entry: RejectionEntry }
  | { kind: "steering"; key: string; round: number; entry: SteeringEntry }
  | { kind: "debate"; key: string; round: number; entry: DisagreementEntry };

export type ItemKind = FeedItem["kind"];

const pad = (n: number) => String(n).padStart(2, "0");

export function itemKey(round: number, kind: ItemKind, n?: number): string {
  const code = { review: "review", retro: "retro", decision: "d", rejection: "x", steering: "s", debate: "u" }[kind];
  return n === undefined ? `r${pad(round)}-${code}` : `r${pad(round)}-${code}${n}`;
}

/** A round's cards in reading order: the look back first, then the retro, the
 * decisions, the rejected ones, the steering committee and the disagreements. */
export function roundItems(log: RoundLog): FeedItem[] {
  const r = log.round;
  const items: FeedItem[] = [];
  if (log.last_round_review) items.push({ kind: "review", key: itemKey(r, "review"), round: r, review: log.last_round_review });
  if (log.retro) items.push({ kind: "retro", key: itemKey(r, "retro"), round: r, retro: log.retro });
  for (const entry of log.decisions) items.push({ kind: "decision", key: itemKey(r, "decision", entry.seq), round: r, entry });
  for (const entry of log.rejections) items.push({ kind: "rejection", key: itemKey(r, "rejection", entry.seq), round: r, entry });
  log.steering.forEach((entry, i) => items.push({ kind: "steering", key: itemKey(r, "steering", i), round: r, entry }));
  for (const entry of log.disagreements) items.push({ kind: "debate", key: itemKey(r, "debate", entry.index), round: r, entry });
  return items;
}

// ------------------------------------------------------------------ what an item is about

/** The log's specs and lines, and the plant's elements, for finding what an item is about. */
export interface LogIndex {
  elements: PlacedElement[];
  specStage: Map<string, string>;
  lineStage: Map<string, string>;
  ids: string[]; // element, spec and line ids, longest first (for mentions in text)
}

export function buildIndex(file: DecisionLogFile | null, manifest: Manifest): LogIndex {
  const elements = manifest.elements.filter(
    (e): e is PlacedElement => e.kind === "machine" || e.kind === "legacy" || e.kind === "utility" || e.kind === "buffer",
  );
  const specStage = new Map<string, string>();
  const lineStage = new Map<string, string>();
  for (const log of file?.rounds ?? []) {
    for (const d of [...log.decisions, ...log.rejections]) {
      const payloads = [d.payload, ...("proposal" in d && d.proposal ? d.proposal.decisions : [])];
      for (const p of payloads) {
        const spec = obj(p.spec);
        if (p.action === "add_machine_spec" && spec.id && spec.stage) specStage.set(str(spec.id), str(spec.stage));
        const line = obj(p.line);
        if (p.action === "add_line" && line.id) lineStage.set(str(line.id), str(p.stage));
      }
    }
  }
  for (const e of elements) {
    if (e.kind === "machine") {
      if (e.stage) specStage.set(e.spec_id, specStage.get(e.spec_id) ?? e.stage);
      if (e.line_id && e.stage) lineStage.set(e.line_id, lineStage.get(e.line_id) ?? e.stage);
    }
  }
  const ids = [
    ...new Set([
      ...elements.filter((e) => e.kind !== "legacy").map((e) => e.id),
      ...specStage.keys(),
      ...lineStage.keys(),
    ]),
  ].sort((a, b) => b.length - a.length);
  return { elements, specStage, lineStage, ids };
}

function payloadsOf(item: FeedItem): Payload[] {
  if (item.kind === "decision") return [item.entry.payload];
  if (item.kind === "rejection") return [item.entry.payload, ...(item.entry.proposal?.decisions ?? [])];
  if (item.kind === "steering") return [item.entry.payload];
  return [];
}

/** The ids a decision is about: the machine it orders (not the other machines of its
 * spec), the spec or line it adds (so the machines built from them), the unit, ... */
function payloadIds(p: Payload): string[] {
  switch (p.action) {
    case "order_machine":
    case "set_install_start":
      return [str(p.machine_id)];
    case "add_machine_spec":
      return [str(obj(p.spec).id)];
    case "add_line":
      return [str(obj(p.line).id)];
    case "order_utility_unit":
      return [str(obj(p.unit).id)];
    case "add_buffer":
      return [str(obj(p.buffer).id)];
    case "add_building":
      return [str(obj(p.building).id)];
    case "add_zone":
      return [str(obj(p.zone).id)];
    case "schedule_removal":
      return [`legacy:${str(p.stage)}`];
    case "hire":
    case "fire":
      return [str(p.staff_id)];
    default:
      return [];
  }
}

function texts(item: FeedItem): LogText[] {
  switch (item.kind) {
    case "review":
      return [item.review.expected, item.review.happened, item.review.assumptions, item.review.adjust];
    case "retro":
      return [...item.retro.went_well, ...item.retro.do_differently, ...item.retro.learned];
    case "decision":
    case "rejection": {
      const e = item.entry;
      const own = item.kind === "decision" ? [item.entry.rationale] : [item.entry.reason];
      const ctrl = item.kind === "decision" && item.entry.controller ? [item.entry.controller.reason] : [];
      const alts = e.alternatives.flatMap((a) => [a.option, a.why_not]);
      const key = e.key_assumption ? [e.key_assumption.assumption, e.key_assumption.would_change_if] : [];
      return [...own, ...ctrl, ...alts, ...key];
    }
    case "steering":
      return [item.entry.project_manager, item.entry.controller];
    case "debate":
      return [item.entry.topic, ...item.entry.positions.map((p) => p.position), item.entry.outcome, item.entry.why];
  }
}

/** Ids named in an item's texts (a disagreement has no structured references). */
function mentioned(item: FeedItem, index: LogIndex): string[] {
  const all = texts(item)
    .flatMap((t) => [t.original, t.translated ?? ""])
    .join(" ");
  return index.ids.filter((id) => new RegExp(`(^|[^\\w-])${id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`).test(all));
}

/** The plant elements an item is about: the ones its decisions name, the machines of a
 * spec or a line it names, the legacy line it removes; for a disagreement, the ones its
 * text names. */
export function relatedElements(item: FeedItem, index: LogIndex): string[] {
  const named = item.kind === "debate" ? mentioned(item, index) : payloadsOf(item).flatMap(payloadIds);
  const out = new Set<string>();
  for (const e of index.elements) {
    const hit =
      named.includes(e.id) ||
      (e.kind === "machine" && (named.includes(e.spec_id) || (e.line_id !== null && named.includes(e.line_id))));
    if (hit) out.add(e.id);
  }
  return [...out];
}

/** The element to select when the item opens in 3D: the first one it names directly. */
export function primaryElement(item: FeedItem, index: LogIndex): string | null {
  const related = relatedElements(item, index);
  if (related.length === 0) return null;
  const direct = item.kind === "debate" ? [] : payloadsOf(item).flatMap(payloadIds);
  return direct.find((id) => related.includes(id)) ?? related[0]!;
}

/** The process steps an item concerns. */
export function itemStages(item: FeedItem, index: LogIndex): string[] {
  const out = new Set<string>();
  for (const p of payloadsOf(item)) {
    if (p.stage) out.add(str(p.stage));
    const spec = obj(p.spec);
    if (spec.stage) out.add(str(spec.stage));
    for (const id of [...payloadIds(p), str(p.spec_id), str(p.line_id)]) {
      const s = index.specStage.get(id) ?? index.lineStage.get(id);
      if (s) out.add(s);
    }
  }
  for (const id of relatedElements(item, index)) {
    const e = index.elements.find((x) => x.id === id);
    if (e && (e.kind === "machine" || e.kind === "legacy") && e.stage) out.add(e.stage);
  }
  return [...out];
}

/** The agents behind an item. */
export function itemAgents(item: FeedItem): string[] {
  switch (item.kind) {
    case "decision":
    case "rejection":
      return [...new Set(item.entry.proposed_by.map(agentOf).concat(item.kind === "decision" && item.entry.controller ? ["S-CTRL"] : []))];
    case "debate":
      return [...new Set(item.entry.positions.map((p) => p.agent).concat(item.entry.winner ? [item.entry.winner] : []))];
    case "steering":
      return ["S-PM", "S-CTRL"];
    default:
      return ["S-PM"];
  }
}

/** The kind of item as the type filter names it, and the decision's action. */
export function itemTypes(item: FeedItem): string[] {
  const types: string[] = [item.kind];
  if ((item.kind === "decision" || item.kind === "rejection") && item.entry.action) types.push(`action:${item.entry.action}`);
  return types;
}

export function searchText(item: FeedItem, manifest?: Manifest): string {
  const parts = texts(item).flatMap((t) => [t.original, t.translated ?? ""]);
  for (const p of payloadsOf(item)) parts.push(JSON.stringify(p), whatText(str(p.action) || null, p, manifest));
  if (item.kind === "decision" || item.kind === "rejection") parts.push(...item.entry.proposed_by, item.entry.action ?? "");
  if (item.kind === "rejection" && item.entry.proposal) parts.push(item.entry.proposal.title, item.entry.proposal.rationale);
  if (item.kind === "debate") parts.push(...item.entry.positions.map((p) => p.agent));
  return parts.join(" ").toLowerCase();
}

// ------------------------------------------------------------------ filters

export interface LogFilter {
  type: string; // "" | ItemKind | "research" | "action:<action>"
  agent: string;
  stage: string;
  q: string;
}

export const NO_FILTER: LogFilter = { type: "", agent: "", stage: "", q: "" };

export function isFiltered(f: LogFilter): boolean {
  return Boolean(f.type || f.agent || f.stage || f.q.trim());
}

export function matches(item: FeedItem, f: LogFilter, index: LogIndex, manifest?: Manifest): boolean {
  if (f.type === "research") return false;
  if (f.type && !itemTypes(item).includes(f.type)) return false;
  if (f.agent && !itemAgents(item).includes(f.agent)) return false;
  if (f.stage && !itemStages(item, index).includes(f.stage)) return false;
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length) {
    const hay = searchText(item, manifest);
    if (!words.every((w) => hay.includes(w))) return false;
  }
  return true;
}

/** A round's research tasks that pass the filter (the type filter shows them only for
 * "all" and "research"). */
export function researchMatches(r: ResearchEntry, f: LogFilter): boolean {
  if (f.type && f.type !== "research") return false;
  if (f.agent && r.agent !== f.agent) return false;
  if (f.stage && r.stage !== f.stage) return false;
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = [r.task_id, r.agent, r.what.original, r.what.translated, r.why.original, r.why.translated, r.result.original, r.result.translated, ...r.queries, ...r.sources.map((s) => `${s.url} ${s.title ?? ""}`)]
    .join(" ")
    .toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** The choices the filters offer, from what the log holds. */
export function filterOptions(file: DecisionLogFile, index: LogIndex) {
  const agents = new Set<string>();
  const actions = new Set<string>();
  const stages = new Set<string>();
  const kinds = new Set<string>();
  for (const log of file.rounds) {
    for (const item of roundItems(log)) {
      kinds.add(item.kind);
      itemAgents(item).forEach((a) => agents.add(a));
      itemStages(item, index).forEach((s) => stages.add(s));
      if ((item.kind === "decision" || item.kind === "rejection") && item.entry.action) actions.add(item.entry.action);
    }
    for (const r of log.research) {
      kinds.add("research");
      agents.add(r.agent);
      if (r.stage) stages.add(r.stage);
    }
  }
  const order = Object.keys(STAGE_LABEL);
  return {
    kinds: (["decision", "rejection", "debate", "steering", "review", "retro", "research"] as const).filter((k) => kinds.has(k)),
    actions: [...actions].sort((a, b) => (ACTION_LABEL[a] ?? a).localeCompare(ACTION_LABEL[b] ?? b, "da")),
    agents: [...agents].filter(Boolean).sort(),
    stages: [...stages].sort((a, b) => {
      const ia = order.indexOf(a);
      const ib = order.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
    }),
  };
}

export const KIND_LABEL: Record<string, string> = {
  decision: "Beslutninger",
  rejection: "Afviste",
  debate: "Uenigheder",
  steering: "Styregruppen",
  review: "Tilbageblik",
  retro: "Kampagne-retro",
  research: "Research",
};

/** A stage's Danish name, also for the research areas that are not flow steps. */
const AREA_LABEL: Record<string, string> = {
  utilities: "Forsyning",
  lab: "Laboratorium",
  sampling: "Prøvetagning",
  building: "Bygning",
  automation: "Automation",
  other: "Andet",
};

export function stageLabel(stage: string): string {
  return STAGE_LABEL[stage as FlowStage] ?? AREA_LABEL[stage] ?? stage;
}

// ------------------------------------------------------------------ an element's history

export interface HistoryItem {
  item: FeedItem;
  round: number;
}

/** Every decision, rejection and disagreement about an element, oldest first. */
export function elementHistory(elementId: string, file: DecisionLogFile, index: LogIndex): HistoryItem[] {
  const out: HistoryItem[] = [];
  for (const log of file.rounds) {
    for (const item of roundItems(log)) {
      if (item.kind === "review" || item.kind === "retro") continue;
      if (relatedElements(item, index).includes(elementId)) out.push({ item, round: log.round });
    }
  }
  return out.sort((a, b) => a.round - b.round);
}

/** One line for an item in a list (the machine card's history). */
export function itemTitle(item: FeedItem, manifest?: Manifest): string {
  switch (item.kind) {
    case "decision":
      return whatText(item.entry.action, item.entry.payload, manifest);
    case "rejection":
      return item.entry.proposal
        ? item.entry.proposal.title
        : item.entry.action
          ? whatText(item.entry.action, item.entry.payload, manifest)
          : `Forslag ${item.entry.proposed_by.join(", ")}`;
    case "debate":
      return text(item.entry.topic);
    case "steering":
      return whatText(str(item.entry.payload.action) || null, item.entry.payload, manifest);
    case "review":
      return "Tilbageblik på sidste runde";
    case "retro":
      return `Kampagne-retro: kampagne ${item.retro.campaign}`;
  }
}
