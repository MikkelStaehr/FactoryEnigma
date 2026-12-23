/**
 * Where everything stands in the scene. The model has no coordinates yet, so the GUI
 * lays the plant out itself: buildings on the plot, zones as strips in their building,
 * and the elements of each zone packed in rows, in flow order.
 *
 * The layout is computed once per run from every element of every round (the
 * manifest), so an element keeps its place over the whole timeline.
 *
 * World coordinates: 1 unit = 1 m, the plot centred on the origin, x along the plot's
 * width, z along its depth (+z is the front, where the trucks dock), y up.
 */

import type {
  BufferElement,
  BuildingElement,
  FlowStage,
  Manifest,
  PlacedElement,
  ZoneElement,
} from "./types";

export interface Rect {
  x: number; // centre
  z: number; // centre
  w: number; // along x
  d: number; // along z
}

export interface PlacedBox extends Rect {
  id: string;
  element: PlacedElement;
  h: number;
  zoneId: string | null;
  buildingId: string | null;
  /** The row in its zone (0 = at the back wall); -1 outside the buildings. */
  row: number;
  /** True when the zone had no room for it: it stands in the zone's overflow row,
   * shrunk by ``scale``, never outside the zone. */
  overflow: boolean;
  /** 1, or the overflow row's shrink factor (the box's w, d and h are already scaled). */
  scale: number;
  /** The height it stands on: 0 on the floor, the host's top when mounted. */
  y: number;
  /** The process machine a small kit, sensor or gateway is mounted on (same zone). */
  mountedOn: string | null;
  /** Small equipment on the floor is drawn at least cabinet size (display only). */
  enlarged: boolean;
  /** The side the seed flow leaves and enters by: the aisle in front of its row, or
   * the aisle behind the overflow row. */
  door: "front" | "back";
}

/** A row of elements in a zone, and the aisle in front of it. */
export interface Row {
  index: number;
  back: number; // z of the row's back edge
  front: number; // z of its front edge (the deepest element)
  aisle: number; // z of the middle of the aisle in front of the row (behind it for the overflow row)
  overflow?: boolean;
}

/** What a zone's layout keeps free or marks: the label's corner and the overflow row. */
export interface ZoneLayout {
  /** The free corner at the zone's front left where its label stands (no equipment). */
  labelPad: Rect | null;
  /** The marked strip along the front wall for what had no room, or null. */
  overflow: Rect | null;
  overflowIds: string[];
}

export interface SceneLayout {
  plot: { w: number; d: number };
  buildings: { element: BuildingElement; rect: Rect; height: number }[];
  zones: { element: ZoneElement; rect: Rect; buildingId: string }[];
  items: Map<string, PlacedBox>;
  /** The rows of each zone, from the back wall forward (the overflow row last). */
  rows: Map<string, Row[]>;
  zoneLayouts: Map<string, ZoneLayout>;
  /** The x of the first building's end walls: raw seed arrives at the left end and
   * pallets leave at the nearer end, at a door in the wall. */
  ends: { left: number; right: number };
}

/** Display order of the stages (the enum's order). The flow order of a round comes
 * from the export (derived.flow), with added steps in their place. */
export const STAGE_ORDER: FlowStage[] = [
  "raw_receipt",
  "pre_cleaning",
  "cleaning_calibration",
  "grinding",
  "optical_sorting",
  "steeping",
  "priming",
  "pelleting",
  "storage",
  "coating",
  "packing",
  "palletizing",
  "shipping",
];

const ZONE_ORDER = [
  "raw_receipt",
  "production",
  "warehouse",
  "analysis_lab",
  "utilities",
  "shipping",
  "office",
  "other",
];

/** Legacy lines have no dimensions in the model: these are display sizes only
 * (width x depth x height, m), and the GUI says so. The export writes each element's
 * size (`size_m`, from export_web.py, the source); these tables only serve exports
 * from before 23 December 2026. */
export const LEGACY_SIZE: Record<string, [number, number, number]> = {
  pre_cleaning: [8, 5, 4],
  cleaning_calibration: [14, 7, 6],
  grinding: [8, 5, 4],
  optical_sorting: [6, 4, 3],
  steeping: [10, 6, 5],
  priming: [8, 5, 4],
  pelleting: [20, 9, 6],
  coating: [8, 5, 4],
  packing: [10, 5, 3.5],
  palletizing: [9, 9, 3],
};

/** Utility units have no dimensions in the model either (display sizes). */
export const UTILITY_SIZE: Record<string, [number, number, number]> = {
  power: [5, 3, 3],
  heat: [7, 3.5, 4],
  compressed_air: [5, 3, 2.6],
  extraction: [7, 4, 8],
};

const BULK_DENSITY_T_PER_M3 = 0.65; // display only: sizes a silo from its capacity
const WAREHOUSE_T_PER_M2 = 1.2; // display only: floor area of a pallet store
const MARGIN = 3; // from the zone's walls
const GAP_X = 3; // between elements in a row (export_web.SPACE_BESIDE_M)
const GAP_Z = 5; // between rows (an aisle; export_web.SPACE_AISLE_M)
const BUILDING_GAP = 14;
const YARD_GAP = 6; // between the back wall and the utility yard
/** The label's free corner at a zone's front left (m); smaller zones get none. */
export const LABEL_PAD = { w: 15, d: 5 };
/** The overflow row along the front wall, behind an aisle (m). */
export const OVERFLOW_DEPTH = 7;
const OVERFLOW_GAP = 1; // between the shrunk elements in it
/** Small equipment that is not mounted is shown at least this big (cabinet, m). */
const MIN_AUX: [number, number, number] = [0.9, 0.7, 1.8];
/** Small enough to be mounted on its machine (footprint, m^2). */
const MOUNT_M2 = 1.5;

function stageIndex(stage: FlowStage | null | undefined): number {
  if (!stage) return STAGE_ORDER.length;
  return STAGE_ORDER.indexOf(stage);
}

function elementStage(e: PlacedElement): FlowStage | null {
  switch (e.kind) {
    case "legacy":
      return e.stage;
    case "machine":
      return e.stage;
    case "buffer":
      return e.to_stage ?? e.from_stage;
    case "utility":
      return null;
  }
}

/** Footprint and height of an element (w along x, d along z, h): the export's size,
 * else (older exports) the spec's or a display size. */
export function elementSize(e: PlacedElement, ceiling = 10): [number, number, number] {
  if (e.size_m) return [...e.size_m];
  switch (e.kind) {
    case "machine":
      return [e.width_m, e.depth_m, e.height_m];
    case "legacy":
      return LEGACY_SIZE[e.stage] ?? [8, 5, 4];
    case "utility":
      return UTILITY_SIZE[e.utility_kind] ?? [5, 3, 3];
    case "buffer":
      return bufferSize(e, ceiling);
  }
}

function bufferSize(e: BufferElement, ceiling: number): [number, number, number] {
  if (e.buffer_kind === "warehouse" || e.buffer_kind === "bag_store") {
    const side = Math.min(30, Math.max(6, Math.sqrt(e.capacity_t / WAREHOUSE_T_PER_M2)));
    return [side, side, Math.min(ceiling - 1, 5)];
  }
  const h = Math.max(3, Math.min(ceiling - 1.5, e.buffer_kind === "silo" ? 14 : 6));
  const volume = e.capacity_t / BULK_DENSITY_T_PER_M3;
  const diameter = Math.min(12, Math.max(2, Math.sqrt((4 * volume) / (Math.PI * h))));
  return [diameter, diameter, h];
}

/** Equipment beside the process: sensors, kits, gateways, MES, samplers (not lab
 * instruments, which stand in the lab). */
export function isAuxiliary(e: PlacedElement): boolean {
  return e.kind === "machine" && e.category !== "process" && e.category !== "lab_instrument";
}

function sortKey(e: PlacedElement): [number, string, number, string] {
  if (isAuxiliary(e)) return [STAGE_ORDER.length + 1, "", 4, e.id]; // together, last
  const kindOrder = { legacy: 0, machine: 1, buffer: 2, utility: 3 }[e.kind];
  const line = e.kind === "machine" ? (e.line_id ?? "~") : "";
  return [stageIndex(elementStage(e)), line, kindOrder, e.id];
}

/** Arrival order: the round an element first stands in the plant (it is ordered), and
 * flow order within a round. A zone is filled in this order, so what has no room is
 * what came when the zone was full. */
function arrival(a: PlacedElement, b: PlacedElement): number {
  return a.first_round - b.first_round || compare(a, b);
}

function compare(a: PlacedElement, b: PlacedElement): number {
  const ka = sortKey(a);
  const kb = sortKey(b);
  for (let i = 0; i < ka.length; i++) {
    const x = ka[i]!;
    const y = kb[i]!;
    if (x < y) return -1;
    if (x > y) return 1;
  }
  return 0;
}

function box(
  e: PlacedElement,
  x: number,
  z: number,
  size: [number, number, number],
  zoneId: string | null,
  buildingId: string | null,
  row: number,
): PlacedBox {
  return {
    id: e.id,
    element: e,
    x,
    z,
    w: size[0],
    d: size[1],
    h: size[2],
    zoneId,
    buildingId,
    row,
    overflow: false,
    scale: 1,
    y: 0,
    mountedOn: null,
    enlarged: false,
    door: "front",
  };
}

interface OpenRow {
  back: number;
  depth: number;
  cursor: number; // x where the next element may start
  items: PlacedBox[];
}

/**
 * Pack a zone's elements in rows from the back wall (-z) forward, in flow order,
 * leaving the label's corner free. An element goes into the first row it fits in
 * (the last row may grow deeper); one that fits in no row is returned as left over.
 */
function packRows(
  elements: { e: PlacedElement; size: [number, number, number] }[],
  area: { left: number; right: number; back: number; front: number },
  pad: Rect | null,
  zoneId: string | null,
  buildingId: string | null,
): { boxes: PlacedBox[]; rows: OpenRow[]; left: typeof elements } {
  const rows: OpenRow[] = [];
  const left: typeof elements = [];
  const usable = area.right - area.left;
  const padLeft = pad ? pad.x - pad.w / 2 : Infinity;
  const padRight = pad ? pad.x + pad.w / 2 : -Infinity;
  const padBack = pad ? pad.z - pad.d / 2 : Infinity;
  /** The first x at or after ``x`` where [x, x+w] x [back, back+d] misses the pad. */
  const clearOfPad = (x: number, w: number, back: number, d: number) =>
    back + d > padBack - 0.5 && x < padRight + GAP_X && x + w > padLeft - 0.5
      ? Math.max(x, padRight + GAP_X)
      : x;

  for (const item of elements) {
    // The long side along the row (shallower rows hold more), unless it is too long.
    let [w, d] = item.size[0] >= item.size[1] ? item.size : [item.size[1], item.size[0], item.size[2]];
    if (w > usable && d <= usable) [w, d] = [d, w];
    let placed = false;
    for (let i = 0; i < rows.length && !placed; i++) {
      const row = rows[i]!;
      const last = i === rows.length - 1;
      if (d > row.depth && !(last && row.back + d <= area.front)) continue;
      const depth = Math.max(row.depth, d);
      const x = clearOfPad(row.cursor, w, row.back, depth);
      if (x + w > area.right + 1e-6) continue;
      row.items.push(box(item.e, x + w / 2, row.back + d / 2, [w, d, item.size[2]], zoneId, buildingId, i));
      row.cursor = x + w + GAP_X;
      row.depth = depth;
      placed = true;
    }
    if (placed) continue;
    const prev = rows[rows.length - 1];
    const back = prev ? prev.back + prev.depth + GAP_Z : area.back;
    const x = clearOfPad(area.left, w, back, d);
    if (back + d > area.front + 1e-6 || x + w > area.right + 1e-6) {
      left.push(item);
      continue;
    }
    rows.push({
      back,
      depth: d,
      cursor: x + w + GAP_X,
      items: [box(item.e, x + w / 2, back + d / 2, [w, d, item.size[2]], zoneId, buildingId, rows.length)],
    });
  }
  return { boxes: rows.flatMap((r) => r.items), rows, left };
}

/** Where small equipment is mounted: on the machine a kit monitors, or on the first
 * process machine of a sensor's or gateway's line, when that stands in the same zone. */
function mountHosts(elements: PlacedElement[]): Map<string, string> {
  const process = elements.filter(
    (e): e is Extract<PlacedElement, { kind: "machine" }> => e.kind === "machine" && e.category === "process",
  );
  const hosts = new Map<string, string>();
  for (const e of elements) {
    if (e.kind !== "machine" || !isAuxiliary(e)) continue;
    const [w, d] = elementSize(e);
    if (w * d > MOUNT_M2) continue;
    const host = e.monitors
      ? process.find((p) => p.id === e.monitors)
      : e.line_id
        ? process.find((p) => p.line_id === e.line_id)
        : undefined;
    if (host && host.zone_id === e.zone_id) hosts.set(e.id, host.id);
  }
  return hosts;
}

/**
 * Lay out one zone: rows from the back wall in flow order, small kits and sensors
 * mounted on their machine, the label's corner kept free, and whatever has no room in
 * an overflow row along the front wall, shrunk to fit. Nothing stands outside the zone.
 */
function packZone(
  elements: PlacedElement[],
  zone: Rect,
  ceiling: number,
  zoneId: string,
  buildingId: string | null,
): { boxes: PlacedBox[]; rows: Row[]; zone: ZoneLayout } {
  const margin = Math.min(MARGIN, 0.12 * Math.min(zone.w, zone.d)); // small rooms: less
  const area = {
    left: zone.x - zone.w / 2 + margin,
    right: zone.x + zone.w / 2 - margin,
    back: zone.z - zone.d / 2 + margin,
    front: zone.z + zone.d / 2 - margin,
  };
  const pad: Rect | null =
    area.right - area.left >= LABEL_PAD.w + 10 && area.front - area.back >= LABEL_PAD.d + 10
      ? {
          x: area.left + LABEL_PAD.w / 2,
          z: area.front - LABEL_PAD.d / 2,
          w: LABEL_PAD.w,
          d: LABEL_PAD.d,
        }
      : null;
  const hosts = mountHosts(elements);
  const floor = [...elements]
    .filter((e) => !hosts.has(e.id))
    .sort(arrival)
    .map((e) => {
      const size = elementSize(e, ceiling);
      if (isAuxiliary(e)) {
        const big: [number, number, number] = [
          Math.max(size[0], MIN_AUX[0]),
          Math.max(size[1], MIN_AUX[1]),
          Math.max(size[2], MIN_AUX[2]),
        ];
        return { e, size: big, enlarged: big.some((v, i) => v !== size[i]) };
      }
      return { e, size, enlarged: false };
    });
  const enlarged = new Set(floor.filter((f) => f.enlarged).map((f) => f.e.id));

  let packed = packRows(floor, area, pad, zoneId, buildingId);
  let strip: Rect | null = null;
  // A small room gets a shallower overflow row and aisle.
  const stripDepth = Math.min(OVERFLOW_DEPTH, 0.35 * (area.front - area.back));
  const stripAisle = Math.min(GAP_Z, 0.15 * (area.front - area.back));
  const stripBoxes: PlacedBox[] = [];
  if (packed.left.length > 0) {
    // No room for everything: pack again in front of an aisle, and put the rest in a
    // marked row along the front wall, shrunk to fit.
    const front = area.front - stripDepth - stripAisle;
    packed = packRows(floor, { ...area, front }, pad, zoneId, buildingId);
    const stripLeft = pad ? pad.x + pad.w / 2 + GAP_X : area.left;
    strip = {
      x: (stripLeft + area.right) / 2,
      z: area.front - stripDepth / 2,
      w: area.right - stripLeft,
      d: stripDepth,
    };
    const rest = packed.left.map((f) => ({
      ...f,
      // The long side along the depth, so the row holds as many as it can.
      w: Math.min(f.size[0], f.size[1]),
      d: Math.max(f.size[0], f.size[1]),
    }));
    // Shrink them to fit, in as many sub-rows as gives them the largest size.
    const stripW = strip.w;
    let best = { k: 0, perRow: rest.length, rows: 1 };
    for (let m = 1; m <= Math.min(4, rest.length); m++) {
      const perRow = Math.ceil(rest.length / m);
      let widest = 0;
      for (let i = 0; i < rest.length; i += perRow) {
        widest = Math.max(widest, rest.slice(i, i + perRow).reduce((s, f) => s + f.w, 0));
      }
      const deepest = Math.max(...rest.map((f) => f.d));
      const k = Math.min(
        1,
        (stripW - 1 - OVERFLOW_GAP * (perRow - 1)) / Math.max(widest, 1e-6),
        ((stripDepth - 1 - OVERFLOW_GAP * (m - 1)) / m) / Math.max(deepest, 1e-6),
      );
      if (k > best.k) best = { k, perRow, rows: m };
    }
    const { k, perRow, rows: subRows } = best;
    const band = strip;
    const rowDepth = (stripDepth - 1) / subRows;
    rest.forEach((f, i) => {
      const sub = Math.floor(i / perRow);
      const first = sub * perRow;
      const x =
        band.x - band.w / 2 + 0.5 +
        rest.slice(first, i).reduce((s, g) => s + g.w * k + OVERFLOW_GAP, 0);
      const z = band.z - band.d / 2 + 0.5 + rowDepth * (sub + 0.5);
      const b = box(f.e, x + (f.w * k) / 2, z, [f.w * k, f.d * k, f.size[2] * k], zoneId, buildingId, -2);
      stripBoxes.push({ ...b, overflow: true, scale: k, door: "back" });
    });
  }

  const rows: Row[] = packed.rows.map((r, i) => ({
    index: i,
    back: r.back,
    front: r.back + r.depth,
    aisle: Math.min(r.back + r.depth + GAP_Z / 2, zone.z + zone.d / 2 - 1),
  }));
  if (strip) {
    const index = rows.length;
    rows.push({
      index,
      back: strip.z - strip.d / 2,
      front: strip.z + strip.d / 2,
      aisle: strip.z - strip.d / 2 - stripAisle / 2,
      overflow: true,
    });
    for (const b of stripBoxes) b.row = index;
  }
  const boxes = [...packed.boxes, ...stripBoxes].map((b) => ({ ...b, enlarged: enlarged.has(b.id) }));

  // Mount the small kits and sensors on their machine's top, along its back edge.
  const byId = new Map(boxes.map((b) => [b.id, b]));
  const mounted = new Map<string, number>();
  for (const e of [...elements].filter((x) => hosts.has(x.id)).sort(compare)) {
    const host = byId.get(hosts.get(e.id)!);
    if (!host) continue;
    const n = mounted.get(host.id) ?? 0;
    mounted.set(host.id, n + 1);
    const [w0, d0, h0] = elementSize(e, ceiling);
    const k = host.scale;
    const [w, d, h] = [Math.max(w0, 0.35) * k, Math.max(d0, 0.35) * k, Math.max(h0, 0.3) * k];
    const step = (Math.max(w0, 0.35) + 0.25) * k;
    const x = host.x - host.w / 2 + 0.3 * k + w / 2 + n * step;
    const b = box(e, Math.min(x, host.x + host.w / 2 - w / 2), host.z - host.d / 2 + 0.25 * k + d / 2, [w, d, h], zoneId, buildingId, host.row);
    boxes.push({ ...b, overflow: host.overflow, scale: k, y: host.h, mountedOn: host.id, door: host.door });
  }

  return {
    boxes,
    rows,
    zone: { labelPad: pad, overflow: strip, overflowIds: stripBoxes.map((b) => b.id) },
  };
}

/** The yard behind the first building: utility units outside any zone, in rows. */
function packYard(elements: PlacedElement[], yard: Rect): PlacedBox[] {
  const area = {
    left: yard.x - yard.w / 2 + MARGIN,
    right: yard.x + yard.w / 2 - MARGIN,
    back: yard.z - yard.d / 2 + MARGIN,
    front: yard.z + yard.d / 2 - MARGIN + 40, // the yard may grow towards the plot edge
  };
  const items = [...elements].sort(compare).map((e) => ({ e, size: elementSize(e, 20) }));
  const packed = packRows(items, area, null, null, null);
  return packed.boxes.map((b) => ({ ...b, row: -1 }));
}

const cached = new WeakMap<Manifest, SceneLayout>();

/** The run's layout, computed once per manifest (the scene and the cards share it). */
export function layoutFor(manifest: Manifest): SceneLayout {
  let layout = cached.get(manifest);
  if (!layout) {
    layout = computeLayout(manifest);
    cached.set(manifest, layout);
  }
  return layout;
}

export function computeLayout(manifest: Manifest): SceneLayout {
  const plot = { w: manifest.plot.width_m, d: manifest.plot.depth_m };
  const buildingsIn = manifest.elements
    .filter((e): e is BuildingElement => e.kind === "building")
    .sort(
      (a, b) =>
        Number(b.existing) - Number(a.existing) ||
        a.first_round - b.first_round ||
        a.id.localeCompare(b.id),
    );
  const zonesIn = manifest.elements.filter((e): e is ZoneElement => e.kind === "zone");
  const placedIn = manifest.elements.filter(
    (e): e is PlacedElement =>
      e.kind === "legacy" || e.kind === "machine" || e.kind === "buffer" || e.kind === "utility",
  );

  // Buildings: the first in the middle, the others in a row to its right.
  const buildings: SceneLayout["buildings"] = [];
  let cursor = 0;
  buildingsIn.forEach((b, i) => {
    const x = i === 0 ? 0 : cursor + BUILDING_GAP + b.width_m / 2;
    const rect = { x, z: 0, w: b.width_m, d: b.depth_m };
    if (i === 0) cursor = b.width_m / 2;
    else cursor = x + b.width_m / 2;
    buildings.push({ element: b, rect, height: b.ceiling_height_m });
  });
  if (buildings.length > 1) {
    // Centre the row on the plot.
    const minX = Math.min(...buildings.map((b) => b.rect.x - b.rect.w / 2));
    const maxX = Math.max(...buildings.map((b) => b.rect.x + b.rect.w / 2));
    const shift = (minX + maxX) / 2;
    buildings.forEach((b) => (b.rect.x -= shift));
  }

  // Zones: strips along each building's width, in proportion to their area.
  const zones: SceneLayout["zones"] = [];
  for (const b of buildings) {
    const own = zonesIn
      .filter((z) => z.building_id === b.element.id)
      .sort(
        (p, q) =>
          ZONE_ORDER.indexOf(p.zone_kind) - ZONE_ORDER.indexOf(q.zone_kind) ||
          p.id.localeCompare(q.id),
      );
    let left = b.rect.x - b.rect.w / 2;
    for (const z of own) {
      const w = Math.min(z.area_m2 / b.rect.d, b.rect.x + b.rect.w / 2 - left);
      zones.push({
        element: z,
        rect: { x: left + w / 2, z: b.rect.z, w, d: b.rect.d },
        buildingId: b.element.id,
      });
      left += w;
    }
  }

  const items = new Map<string, PlacedBox>();
  const rows = new Map<string, Row[]>();
  const zoneLayouts = new Map<string, ZoneLayout>();
  for (const zone of zones) {
    const inZone = placedIn.filter((e) => "zone_id" in e && e.zone_id === zone.element.id);
    const ceiling = buildings.find((b) => b.element.id === zone.buildingId)?.height ?? 10;
    const packed = packZone(inZone, zone.rect, ceiling, zone.element.id, zone.buildingId);
    for (const b of packed.boxes) items.set(b.id, b);
    rows.set(zone.element.id, packed.rows);
    zoneLayouts.set(zone.element.id, packed.zone);
  }

  // Elements outside any zone (utility units on the plot): a yard behind the first
  // building, growing back towards the plot's edge. The docks are at its end walls.
  const first = buildings[0]?.rect ?? { x: 0, z: 0, w: 60, d: 40 };
  const outside = placedIn.filter((e) => !items.has(e.id));
  const yardDepth = 14;
  const yard: Rect = {
    x: first.x,
    z: first.z - first.d / 2 - YARD_GAP - yardDepth / 2,
    w: first.w,
    d: yardDepth + 2 * MARGIN,
  };
  // Rows go from the yard's back (-z, away from the building) forward: flip them so
  // the first row stands nearest the building.
  for (const b of packYard(outside, yard)) {
    const flipped = 2 * yard.z - b.z;
    items.set(b.id, { ...b, z: flipped });
  }

  return {
    plot,
    buildings,
    zones,
    items,
    rows,
    zoneLayouts,
    ends: { left: first.x - first.w / 2, right: first.x + first.w / 2 },
  };
}

/** True when two boxes overlap on the floor (used by the tests). */
export function overlaps(a: Rect, b: Rect): boolean {
  return (
    Math.abs(a.x - b.x) * 2 < a.w + b.w - 1e-6 && Math.abs(a.z - b.z) * 2 < a.d + b.d - 1e-6
  );
}

/** True when ``inner`` lies inside ``outer``. */
export function inside(inner: Rect, outer: Rect): boolean {
  return (
    inner.x - inner.w / 2 >= outer.x - outer.w / 2 - 1e-6 &&
    inner.x + inner.w / 2 <= outer.x + outer.w / 2 + 1e-6 &&
    inner.z - inner.d / 2 >= outer.z - outer.d / 2 - 1e-6 &&
    inner.z + inner.d / 2 <= outer.z + outer.d / 2 + 1e-6
  );
}
