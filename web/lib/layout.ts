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
  LegacyElement,
  Manifest,
  PlacedElement,
  UtilityElement,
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
  /** True when the element did not fit in its zone and stands outside it. */
  overflow: boolean;
}

/** A row of elements in a zone, and the aisle in front of it (where the flow runs). */
export interface Row {
  index: number;
  back: number; // z of the row's back edge
  front: number; // z of its front edge (the deepest element)
  aisle: number; // z of the middle of the aisle in front of the row
}

export interface SceneLayout {
  plot: { w: number; d: number };
  buildings: { element: BuildingElement; rect: Rect; height: number }[];
  zones: { element: ZoneElement; rect: Rect; buildingId: string }[];
  items: Map<string, PlacedBox>;
  /** The rows of each zone, from the back wall forward. */
  rows: Map<string, Row[]>;
  /** The x of the first building's end walls: raw seed arrives at the left end and
   * pallets leave at the nearer end, each in the aisle of the step it serves. */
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
 * (width x depth x height, m), and the GUI says so. */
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
const GAP_X = 3; // between elements in a row
const GAP_Z = 5; // between rows (an aisle)
const BUILDING_GAP = 14;
const YARD_GAP = 6; // between the back wall and the utility yard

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

/** Footprint and height of an element (w along x, d along z, h). */
export function elementSize(e: PlacedElement, ceiling = 10): [number, number, number] {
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

function sortKey(e: PlacedElement): [number, string, number, string] {
  const kindOrder = { legacy: 0, machine: 1, buffer: 2, utility: 3 }[e.kind];
  const line = e.kind === "machine" ? (e.line_id ?? "~") : "";
  return [stageIndex(elementStage(e)), line, kindOrder, e.id];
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

/** Pack elements into a rectangle in rows, from the back (-z) to the front. */
function packRows(
  elements: PlacedElement[],
  area: Rect,
  ceiling: number,
  zoneId: string | null,
  buildingId: string | null,
): { boxes: PlacedBox[]; rows: Row[] } {
  const left = area.x - area.w / 2 + MARGIN;
  const right = area.x + area.w / 2 - MARGIN;
  const back = area.z - area.d / 2 + MARGIN;
  const front = area.z + area.d / 2 - MARGIN;
  const usable = right - left;
  const placed: PlacedBox[] = [];
  const rows: Row[] = [];
  let x = left;
  let rowZ = back;
  let rowDepth = 0;
  const closeRow = () => {
    if (rowDepth === 0) return;
    const rowFront = rowZ + rowDepth;
    rows.push({
      index: rows.length,
      back: rowZ,
      front: rowFront,
      aisle: Math.min(rowFront + GAP_Z / 2, area.z + area.d / 2 - 1),
    });
  };
  for (const e of [...elements].sort(compare)) {
    const size = elementSize(e, ceiling);
    let [w, d] = size;
    const h = size[2];
    if (w > usable && d <= usable) [w, d] = [d, w]; // turn it to fit
    if (x > left && x + w > right) {
      closeRow();
      rowZ += rowDepth + GAP_Z;
      x = left;
      rowDepth = 0;
    }
    const overflow = x + w > right + 1e-6 || rowZ + d > front + 1e-6;
    placed.push({
      id: e.id,
      element: e,
      x: x + w / 2,
      z: rowZ + d / 2,
      w,
      d,
      h,
      zoneId,
      buildingId,
      row: rows.length,
      overflow,
    });
    x += w + GAP_X;
    rowDepth = Math.max(rowDepth, d);
  }
  closeRow();
  return { boxes: placed, rows };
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
  for (const zone of zones) {
    const inZone = placedIn.filter((e) => "zone_id" in e && e.zone_id === zone.element.id);
    const ceiling = buildings.find((b) => b.element.id === zone.buildingId)?.height ?? 10;
    const packed = packRows(inZone, zone.rect, ceiling, zone.element.id, zone.buildingId);
    for (const box of packed.boxes) items.set(box.id, box);
    rows.set(zone.element.id, packed.rows);
  }

  // Elements outside any zone (utility units on the plot): a yard behind the first
  // building. The docks are at its end walls.
  const first = buildings[0]?.rect ?? { x: 0, z: 0, w: 60, d: 40 };
  const outside = placedIn.filter((e) => !items.has(e.id));
  const yardDepth = 14;
  const yard: Rect = {
    x: first.x,
    z: first.z - first.d / 2 - YARD_GAP - yardDepth / 2,
    w: first.w,
    d: yardDepth + 2 * MARGIN,
  };
  const packedYard = packRows(outside as (UtilityElement | LegacyElement)[], yard, 20, null, null);
  for (const box of packedYard.boxes) items.set(box.id, { ...box, row: -1, overflow: false });

  return {
    plot,
    buildings,
    zones,
    items,
    rows,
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
