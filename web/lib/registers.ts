/**
 * The registers beside the decision log's feed: the orders, the research and the staff.
 * They read registers.json (written by `ubs-sim export-web` from the last exported state:
 * sim/src/ubs_sim/export_registers.py) and join it with the decision log (who proposed
 * an order, why a person was hired, the controller's reserve, which decision used a
 * research task's sources). Pure functions, so they are tested without a browser.
 */

import {
  canonicalRef,
  type DecisionLogFile,
  itemKey,
  type LogText,
  type Payload,
  type RejectedBy,
  type ResearchEntry,
  ROLE_LABEL,
  stageLabel,
  text,
  whatText,
} from "./decisions";
import type { Figure, Manifest } from "./types";

// ------------------------------------------------------------------ the file

export type OrderKind = "machine" | "utility" | "buffer" | "building";
export type Confidence = "low" | "medium" | "high";

export interface OrderRow {
  kind: OrderKind;
  id: string;
  what: string;
  category: string;
  supplier: string | null;
  model: string | null;
  spec_id: string | null;
  stage: string | null;
  line_id: string | null;
  zone_id: string | null;
  ordered_round: number;
  delivery_round: number | null;
  delay_rounds: number;
  install_round: number | null;
  ready_round: number | null;
  status: string | null;
  price: Figure | null;
  confidence: Confidence | null; // null: a sourced price
  price_final: boolean;
  final_round: number | null;
  overrun_eur: number;
  overrun_round: number | null;
  overrun_share: number | null;
  final_price_eur: number | null;
  capacity_t?: number;
}

export interface StaffRow {
  id: string;
  name: string | null;
  role: string;
  wage_class: string;
  hourly_rate_dkk: number;
  hours_per_month: number | null;
  specialty: string | null;
  hired_round: number;
  left_round: number | null;
  employed: boolean;
  monthly_cost_eur: number;
  cost_to_date_eur: number;
  cost_center: string;
  booked_as: "capex" | "opex";
}

export interface OperatorsEntry {
  by_round: { round: number; eur: number }[];
  total_eur: number;
  last_eur: number;
}

export interface CatalogFigure {
  name: string;
  value: number;
  unit?: string | null;
  note?: string | null;
}

export interface CatalogProduct {
  model: string | null;
  kind: string | null;
  stages: string[];
  figures: CatalogFigure[];
}

export interface CatalogPage {
  id: string;
  supplier: string | null;
  url: string;
  title: string | null;
  fetched: string | null;
  run_id: string | null;
  round: number | null;
  agent_id: string | null;
  pdf: boolean;
  notes: string | null;
  products: CatalogProduct[];
}

export interface PriceSource {
  url: string;
  gives?: string;
}

export interface PriceItem {
  item: string;
  unit: string;
  value: number;
  interval?: [number, number] | null;
  confidence?: string | null;
  basis?: string;
  sources?: PriceSource[];
}

export interface PriceCategory {
  id: string;
  name: string;
  researched: string | null;
  searched: string | null;
  items: PriceItem[];
  ubs_answers: string[];
}

export interface Benchmark {
  id: string;
  name: string;
  value: number;
  unit: string;
  period?: string;
  covers?: string;
  note?: string;
  sources?: PriceSource[];
}

export interface UbsPriceAnswer {
  id: string;
  question: string;
  answer: string;
  affects: string;
}

export interface RegistersFile {
  format_version: number;
  run_id: string;
  round: number;
  capex_budget_eur: number;
  orders: OrderRow[];
  staff: StaffRow[];
  operators: OperatorsEntry;
  catalog: {
    pages_dir: string;
    prices_file: string | null;
    pages: CatalogPage[];
    price_categories: PriceCategory[];
    benchmarks: Benchmark[];
    ubs_price_answers: UbsPriceAnswer[];
  };
}

// ------------------------------------------------------------------ tabs and sorting

export type RegisterTab = "orders" | "research" | "staff";
export type LogTab = "feed" | RegisterTab;

export const TABS: { id: LogTab; label: string }[] = [
  { id: "feed", label: "Feed" },
  { id: "orders", label: "Bestillinger" },
  { id: "research", label: "Research" },
  { id: "staff", label: "Personale" },
];

export function tabOf(value: string | undefined): LogTab {
  return TABS.some((t) => t.id === value) ? (value as LogTab) : "feed";
}

export type SortDir = "asc" | "desc";
export type SortValue = string | number | null | undefined;

/** Rows sorted by a column; rows without a value last in both directions, and the
 * order otherwise kept (stable). */
export function sortRows<T>(rows: T[], value: (row: T) => SortValue, dir: SortDir): T[] {
  const sign = dir === "asc" ? 1 : -1;
  return rows
    .map((row, i) => ({ row, i, v: value(row) }))
    .sort((a, b) => {
      const ea = a.v === null || a.v === undefined || a.v === "";
      const eb = b.v === null || b.v === undefined || b.v === "";
      if (ea || eb) return ea === eb ? a.i - b.i : ea ? 1 : -1;
      const c =
        typeof a.v === "number" && typeof b.v === "number"
          ? a.v - b.v
          : String(a.v).localeCompare(String(b.v), "da", { numeric: true, sensitivity: "base" });
      return c * sign || a.i - b.i;
    })
    .map((x) => x.row);
}

function words(q: string): string[] {
  return q.toLowerCase().split(/\s+/).filter(Boolean);
}

function hasWords(hay: (string | null | undefined)[], q: string): boolean {
  const w = words(q);
  if (!w.length) return true;
  const all = hay.filter(Boolean).join(" ").toLowerCase();
  return w.every((x) => all.includes(x));
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function obj(value: unknown): Payload {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Payload) : {};
}

function figure(value: unknown): Figure | null {
  const o = obj(value);
  return typeof o.value === "number" ? (o as unknown as Figure) : null;
}

/** Where a row opens in the feed: a decision's or a rejection's card. */
export interface DecisionRef {
  round: number;
  key: string;
}

// ------------------------------------------------------------------ orders

export const ORDER_ACTIONS = ["order_machine", "order_utility_unit", "add_buffer", "add_building"];

/** What a decision orders: the kind and id of the asset, or null. */
export function orderTarget(p: Payload): { kind: OrderKind; id: string } | null {
  switch (p.action) {
    case "order_machine":
      return p.machine_id ? { kind: "machine", id: str(p.machine_id) } : null;
    case "order_utility_unit":
      return obj(p.unit).id ? { kind: "utility", id: str(obj(p.unit).id) } : null;
    case "add_buffer":
      return obj(p.buffer).id ? { kind: "buffer", id: str(obj(p.buffer).id) } : null;
    case "add_building":
      return obj(p.building).id ? { kind: "building", id: str(obj(p.building).id) } : null;
    default:
      return null;
  }
}

export interface ReserveInfo {
  eur: number;
  share: number;
  confidence: string;
  released_round: number | null; // null: still held after the last round
}

export interface OrderView {
  key: string;
  rejected: boolean;
  kind: OrderKind;
  id: string;
  what: string;
  supplier: string | null;
  model: string | null;
  stage: string | null;
  line_id: string | null;
  zone_id: string | null;
  ordered_round: number | null;
  delivery_round: number | null;
  delay_rounds: number;
  ready_round: number | null;
  status: string; // the simulator's status, or "rejected"
  price: Figure | null;
  confidence: Confidence | "source" | null;
  price_final: boolean;
  final_price_eur: number | null;
  overrun_eur: number;
  overrun_share: number | null;
  reserve: ReserveInfo | null;
  reserve_known: boolean; // the log keeps the reserves (rows saved before it do not)
  proposed_by: string[];
  decision: DecisionRef | null;
  rejected_round: number | null;
  rejected_by: RejectedBy | null;
  reason: LogText | null;
}

interface SpecInfo {
  model: string | null;
  manufacturer: string | null;
  stage: string | null;
  price: Figure | null;
}

/** The machine specs the log and the orders know: model, maker, step and price. */
function specIndex(reg: RegistersFile | null, log: DecisionLogFile | null): Map<string, SpecInfo> {
  const specs = new Map<string, SpecInfo>();
  for (const round of log?.rounds ?? []) {
    const payloads = [
      ...round.decisions.map((d) => d.payload),
      ...round.rejections.flatMap((r) => [r.payload, ...(r.proposal?.decisions ?? [])]),
    ];
    for (const p of payloads) {
      if (p.action !== "add_machine_spec") continue;
      const s = obj(p.spec);
      if (!s.id || specs.has(str(s.id))) continue;
      specs.set(str(s.id), {
        model: str(s.model) || null,
        manufacturer: str(s.manufacturer) || null,
        stage: str(s.stage) || null,
        price: figure(s.price_eur),
      });
    }
  }
  for (const o of reg?.orders ?? []) {
    if (o.spec_id && !specs.has(o.spec_id)) {
      specs.set(o.spec_id, { model: o.model, manufacturer: o.supplier, stage: o.stage, price: o.price });
    }
  }
  return specs;
}

/** The reserve the controller held for an order: its size when first held, and the
 * round after the last round that held it. */
export function reserveOf(kind: OrderKind, id: string, log: DecisionLogFile | null): ReserveInfo | null {
  const rounds = (log?.rounds ?? []).filter((r) => Array.isArray(r.reserves));
  let first: ReserveInfo | null = null;
  let last = -1;
  for (const r of rounds) {
    const hit = r.reserves!.find((x) => x.kind === kind && x.id === id);
    if (!hit) continue;
    if (!first) first = { eur: hit.reserve_eur, share: hit.share, confidence: hit.confidence, released_round: null };
    last = r.round;
  }
  if (!first) return null;
  const after = rounds.find((r) => r.round > last); // the first round without it
  return { ...first, released_round: after ? after.round : null };
}

function orderDecision(kind: OrderKind, id: string, log: DecisionLogFile | null, round?: number) {
  const hits = (log?.rounds ?? []).flatMap((r) =>
    r.decisions
      .filter((d) => {
        const t = orderTarget(d.payload);
        return t !== null && t.kind === kind && t.id === id;
      })
      .map((d) => ({ round: r.round, entry: d })),
  );
  return hits.find((h) => h.round === round) ?? hits[0] ?? null;
}

/** Every order in registers.json with who proposed it and its reserve, and (for the
 * "show rejected" filter) every order a rejection names, from the decision log. */
export function orderViews(reg: RegistersFile | null, log: DecisionLogFile | null, manifest?: Manifest): OrderView[] {
  const reserveKnown = (log?.rounds ?? []).some((r) => Array.isArray(r.reserves));
  const out: OrderView[] = [];
  for (const o of reg?.orders ?? []) {
    const hit = orderDecision(o.kind, o.id, log, o.ordered_round);
    out.push({
      key: o.id,
      rejected: false,
      kind: o.kind,
      id: o.id,
      what: o.what,
      supplier: o.supplier,
      model: o.model,
      stage: o.stage,
      line_id: o.line_id,
      zone_id: o.zone_id,
      ordered_round: o.ordered_round,
      delivery_round: o.delivery_round,
      delay_rounds: o.delay_rounds,
      ready_round: o.ready_round,
      status: o.status ?? "on_order",
      price: o.price,
      confidence: o.confidence ?? (o.price?.source ? "source" : null),
      price_final: o.price_final,
      final_price_eur: o.final_price_eur,
      overrun_eur: o.overrun_eur,
      overrun_share: o.overrun_share,
      reserve: reserveOf(o.kind, o.id, log),
      reserve_known: reserveKnown,
      proposed_by: (hit?.entry.proposed_by ?? []).map(canonicalRef),
      decision: hit ? { round: hit.round, key: itemKey(hit.round, "decision", hit.entry.seq) } : null,
      rejected_round: null,
      rejected_by: null,
      reason: null,
    });
  }

  const specs = specIndex(reg, log);
  for (const round of log?.rounds ?? []) {
    // A proposal the project manager rejected in part: the orders it took from it in the
    // same round are decisions, not rejections.
    const taken = new Set(
      round.decisions.map((d) => orderTarget(d.payload)).flatMap((t) => (t ? [`${t.kind}:${t.id}`] : [])),
    );
    for (const r of round.rejections) {
      const own = orderTarget(r.payload) ? [r.payload] : [];
      const fromProposal = (r.proposal?.decisions ?? []).filter((p) => {
        const t = orderTarget(p);
        return t !== null && !taken.has(`${t.kind}:${t.id}`);
      });
      const payloads = [...own, ...fromProposal];
      const key = itemKey(round.round, "rejection", r.seq);
      const seen = new Set<string>();
      for (const p of payloads) {
        const target = orderTarget(p)!;
        if (seen.has(target.id)) continue;
        seen.add(target.id);
        const spec = p.action === "order_machine" ? specs.get(str(p.spec_id)) : undefined;
        const unit = obj(p.unit);
        const buffer = obj(p.buffer);
        const building = obj(p.building);
        const price =
          (p === r.payload ? r.price : null) ??
          spec?.price ??
          figure(unit.price_eur) ??
          figure(buffer.price_eur) ??
          figure(building.price_eur);
        out.push({
          key: `${key}:${target.id}`,
          rejected: true,
          kind: target.kind,
          id: target.id,
          what:
            spec?.model ??
            (str(unit.description) || str(buffer.name) || str(building.name) || whatText(str(p.action), p, manifest)),
          supplier: spec?.manufacturer ?? null,
          model: spec?.model ?? null,
          stage: spec?.stage ?? (str(buffer.from_stage) || null),
          line_id: str(p.line_id) || null,
          zone_id: str(p.zone_id) || str(unit.zone_id) || str(buffer.zone_id) || null,
          ordered_round: null,
          delivery_round: null,
          delay_rounds: 0,
          ready_round: null,
          status: "rejected",
          price,
          confidence: price ? (price.estimate !== undefined ? (price.confidence ?? "low") : "source") : null,
          price_final: false,
          final_price_eur: null,
          overrun_eur: 0,
          overrun_share: null,
          reserve: null,
          reserve_known: reserveKnown,
          proposed_by: r.proposed_by.map(canonicalRef),
          decision: { round: round.round, key },
          rejected_round: round.round,
          rejected_by: r.by,
          reason: r.reason,
        });
      }
    }
  }
  return out;
}

export interface OrderFilter {
  kind: string;
  status: string;
  stage: string;
  q: string;
  rejected: boolean;
}

export const NO_ORDER_FILTER: OrderFilter = { kind: "", status: "", stage: "", q: "", rejected: false };

export function orderMatches(o: OrderView, f: OrderFilter): boolean {
  if (o.rejected && !f.rejected) return false;
  if (f.kind && o.kind !== f.kind) return false;
  if (f.status && o.status !== f.status) return false;
  if (f.stage && o.stage !== f.stage) return false;
  return hasWords(
    [o.id, o.what, o.supplier, o.model, o.stage && stageLabel(o.stage), o.line_id, ...o.proposed_by, o.reason && text(o.reason)],
    f.q,
  );
}

export interface OrderTotals {
  count: number;
  estimated: number; // the estimated (or sourced) prices
  overrun: number; // overruns booked
  capex: number; // estimated + overruns: what the orders cost the budget
  reserveHeld: number; // reserves still held after the last round
}

/** The sums under the orders (the rejected ones do not count). */
export function orderTotals(rows: OrderView[]): OrderTotals {
  const kept = rows.filter((o) => !o.rejected);
  const estimated = kept.reduce((s, o) => s + (o.price?.value ?? 0), 0);
  const overrun = kept.reduce((s, o) => s + o.overrun_eur, 0);
  return {
    count: kept.length,
    estimated,
    overrun,
    capex: estimated + overrun,
    reserveHeld: kept.reduce((s, o) => s + (o.reserve && o.reserve.released_round === null ? o.reserve.eur : 0), 0),
  };
}

export const ORDER_KIND_LABEL: Record<OrderKind, string> = {
  machine: "Maskine",
  utility: "Forsyning",
  buffer: "Buffer",
  building: "Bygning",
};

export const ORDER_STATUS_LABEL: Record<string, string> = {
  planned: "planlagt",
  on_order: "bestilt",
  in_storage: "på lager",
  commissioning: "installeres",
  waiting_for_utilities: "venter på forsyning",
  operational: "i drift",
  under_construction: "under opførelse",
  ready: "klar",
  rejected: "afvist",
};

export const CONFIDENCE_LABEL: Record<string, string> = {
  low: "lav",
  medium: "middel",
  high: "høj",
  source: "kilde",
};

// ------------------------------------------------------------------ research

export interface UsedIn {
  round: number;
  key: string;
  label: string;
}

export interface ResearchView {
  key: string;
  round: number;
  entry: ResearchEntry;
  stage: string | null;
  used: UsedIn[];
}

/** A URL as sources are compared: no scheme, no www., no fragment, no trailing slash. */
export function normalizeUrl(url: string): string {
  try {
    const u = new URL(url);
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    return `${host}${u.pathname.replace(/\/+$/, "")}${u.search}`;
  } catch {
    return url.trim().replace(/\/+$/, "").toLowerCase();
  }
}

/** Every source URL in a decision's numbers (a Figure's `source`). */
function sourcesIn(value: unknown, out: Set<string> = new Set()): Set<string> {
  if (Array.isArray(value)) value.forEach((v) => sourcesIn(v, out));
  else if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) {
      if (k === "source" && typeof v === "string" && /^https?:\/\//.test(v)) out.add(normalizeUrl(v));
      else sourcesIn(v, out);
    }
  }
  return out;
}

/** Every research task over the rounds, with its step (or the step of the order it was
 * for) and the decisions in its own or a later round that cite one of its sources. */
export function researchViews(log: DecisionLogFile | null, reg: RegistersFile | null, manifest?: Manifest): ResearchView[] {
  const cited = new Map<string, UsedIn[]>();
  for (const round of log?.rounds ?? []) {
    for (const d of round.decisions) {
      const use = { round: round.round, key: itemKey(round.round, "decision", d.seq), label: whatText(d.action, d.payload, manifest) };
      for (const url of sourcesIn([d.payload, d.price])) {
        const list = cited.get(url) ?? [];
        if (!list.some((u) => u.key === use.key)) list.push(use);
        cited.set(url, list);
      }
    }
  }
  const elementStage = new Map<string, string>();
  for (const e of manifest?.elements ?? []) {
    if (e.kind === "machine" && e.stage) elementStage.set(e.id, e.stage);
  }
  for (const o of reg?.orders ?? []) if (o.stage) elementStage.set(o.id, o.stage);

  const out: ResearchView[] = [];
  for (const round of log?.rounds ?? []) {
    for (const r of round.research) {
      const used = new Map<string, UsedIn>();
      for (const s of r.sources) {
        for (const u of cited.get(normalizeUrl(s.url)) ?? []) if (u.round >= round.round) used.set(u.key, u);
      }
      out.push({
        key: `r${String(round.round).padStart(2, "0")}-${r.task_id}`,
        round: round.round,
        entry: r,
        stage: r.stage ?? (r.for_order ? (elementStage.get(r.for_order) ?? null) : null),
        used: [...used.values()].sort((a, b) => a.round - b.round || a.key.localeCompare(b.key)),
      });
    }
  }
  return out;
}

export interface ResearchFilter {
  agent: string;
  stage: string;
  status: string;
  used: string; // "" | "yes" | "no"
  q: string;
}

export const NO_RESEARCH_FILTER: ResearchFilter = { agent: "", stage: "", status: "", used: "", q: "" };

export function researchViewMatches(v: ResearchView, f: ResearchFilter): boolean {
  const r = v.entry;
  if (f.agent && r.agent !== f.agent) return false;
  if (f.stage && v.stage !== f.stage) return false;
  if (f.status && r.status !== f.status) return false;
  if (f.used === "yes" && !v.used.length) return false;
  if (f.used === "no" && v.used.length) return false;
  return hasWords(
    [r.task_id, r.agent, r.what.original, r.what.translated, r.result.original, r.result.translated, r.for_order, ...r.queries, ...r.sources.map((s) => `${s.url} ${s.title ?? ""}`)],
    f.q,
  );
}

/** The price catalog's categories in Danish (prices.yaml names them in English). */
const PRICE_CATEGORY_LABEL: Record<string, string> = {
  pelleting: "Pillering inkl. tørring",
  storage: "Siloer og buffere",
  utilities: "Forsyning",
  lab: "Frølaboratorium",
  building: "Hal pr. m²",
};

export function priceCategoryLabel(category: { id: string; name: string }): string {
  if (PRICE_CATEGORY_LABEL[category.id]) return PRICE_CATEGORY_LABEL[category.id]!;
  const stage = stageLabel(category.id);
  return stage !== category.id ? stage : category.name;
}

/** A supplier's name without what the extract added in brackets. */
export function supplierName(supplier: string | null): string {
  const name = (supplier ?? "").split(" (")[0]!.trim();
  return name || "Ukendt leverandør";
}

export interface SupplierGroup {
  supplier: string;
  pages: CatalogPage[];
}

/** The catalog's pages by supplier, filtered by words and step. */
export function supplierGroups(pages: CatalogPage[], q: string, stage: string): SupplierGroup[] {
  const groups = new Map<string, CatalogPage[]>();
  for (const p of pages) {
    if (stage && !p.products.some((x) => x.stages.includes(stage))) continue;
    const hay = [p.supplier, p.title, p.url, p.notes, ...p.products.flatMap((x) => [x.model, x.kind, ...x.stages])];
    if (!hasWords(hay, q)) continue;
    const name = supplierName(p.supplier);
    groups.set(name, [...(groups.get(name) ?? []), p]);
  }
  return [...groups.entries()]
    .map(([supplier, list]) => ({ supplier, pages: list }))
    .sort((a, b) => a.supplier.localeCompare(b.supplier, "da"));
}

// ------------------------------------------------------------------ staff

export const WAGE_LABEL: Record<string, string> = {
  blue_collar: "Timelønnet",
  white_collar: "Funktionær",
  management: "Ledelse",
  consultant: "Konsulent",
};

export interface StaffView {
  key: string;
  id: string;
  name: string | null;
  role: string;
  roleLabel: string;
  wage_class: string;
  hired_round: number | null;
  left_round: number | null;
  employed: boolean;
  hours_per_month: number | null;
  specialty: string | null;
  monthly_eur: number;
  to_date_eur: number;
  booked_as: "capex" | "opex";
  rationale: LogText | null;
  why: "decision" | "start" | "none" | "crews";
  decision: DecisionRef | null;
  operators: boolean;
}

function capital(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Every person (and the shift crews as one row), with why they were hired. */
export function staffViews(reg: RegistersFile | null, log: DecisionLogFile | null): StaffView[] {
  const hires = new Map<string, { round: number; key: string; rationale: LogText }>();
  for (const round of log?.rounds ?? []) {
    for (const d of round.decisions) {
      if (d.action === "hire" && d.payload.staff_id && !hires.has(str(d.payload.staff_id))) {
        hires.set(str(d.payload.staff_id), { round: round.round, key: itemKey(round.round, "decision", d.seq), rationale: d.rationale });
      }
    }
  }
  const rows: StaffView[] = (reg?.staff ?? []).map((s) => {
    const hire = hires.get(s.id);
    return {
      key: s.id,
      id: s.id,
      name: s.name,
      role: s.role,
      roleLabel: capital(ROLE_LABEL[s.role] ?? s.role),
      wage_class: s.wage_class,
      hired_round: s.hired_round,
      left_round: s.left_round,
      employed: s.employed,
      hours_per_month: s.hours_per_month,
      specialty: s.specialty,
      monthly_eur: s.monthly_cost_eur,
      to_date_eur: s.cost_to_date_eur,
      booked_as: s.booked_as,
      rationale: hire?.rationale ?? null,
      why: hire ? "decision" : s.hired_round === 1 ? "start" : "none",
      decision: hire ? { round: hire.round, key: hire.key } : null,
      operators: false,
    };
  });
  const ops = reg?.operators;
  if (ops && ops.total_eur > 0) {
    const first = ops.by_round.find((r) => r.eur > 0)?.round ?? null;
    rows.push({
      key: "operators",
      id: "skiftehold",
      name: null,
      role: "operator",
      roleLabel: "Operatører (skiftehold)",
      wage_class: "blue_collar",
      hired_round: first,
      left_round: null,
      employed: ops.last_eur > 0,
      hours_per_month: null,
      specialty: null,
      monthly_eur: ops.last_eur,
      to_date_eur: ops.total_eur,
      booked_as: "opex",
      rationale: null,
      why: "crews",
      decision: null,
      operators: true,
    });
  }
  return rows;
}

export interface StaffFilter {
  booked: string; // "" | "capex" | "opex"
  role: string;
  now: boolean; // only those employed after the last round
  q: string;
}

export const NO_STAFF_FILTER: StaffFilter = { booked: "", role: "", now: false, q: "" };

export function staffMatches(s: StaffView, f: StaffFilter): boolean {
  if (f.booked && s.booked_as !== f.booked) return false;
  if (f.role && s.role !== f.role) return false;
  if (f.now && !s.employed) return false;
  return hasWords([s.id, s.name, s.roleLabel, s.specialty, s.rationale && text(s.rationale)], f.q);
}

export interface StaffTotals {
  people: number;
  monthly: number; // a month's cost of those employed now
  toDate: number;
  capex: number;
  opex: number;
}

export function staffTotals(rows: StaffView[]): StaffTotals {
  return {
    people: rows.filter((s) => !s.operators && s.employed).length,
    monthly: rows.reduce((sum, s) => sum + (s.employed ? s.monthly_eur : 0), 0),
    toDate: rows.reduce((sum, s) => sum + s.to_date_eur, 0),
    capex: rows.reduce((sum, s) => sum + (s.booked_as === "capex" ? s.to_date_eur : 0), 0),
    opex: rows.reduce((sum, s) => sum + (s.booked_as === "opex" ? s.to_date_eur : 0), 0),
  };
}

// ------------------------------------------------------------------ the address

/** The register's state in the address: empty values are left out. */
export function registerQuery(tab: RegisterTab, state: Record<string, string | boolean | null | undefined>): Record<string, string | null> {
  const out: Record<string, string | null> = { tab };
  for (const [k, v] of Object.entries(state)) {
    out[k] = v === true ? "1" : v ? String(v) : null;
  }
  return out;
}
