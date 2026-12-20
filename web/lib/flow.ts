/**
 * The seed flow of a round: streams between the equipment that ran each step, one per
 * line, each carrying its share of the tons that moved in the round (from the round
 * report), shown as particles.
 *
 * The streams follow the aisles: out of a machine to the aisle in front of its row,
 * along the aisle, and into the next machine; between zones they turn down the
 * corridor at the zone border. Corners are rounded.
 */

import type { PlacedBox, Row, SceneLayout } from "./layout";
import { lineNumbers, lineTone, type Tone } from "./lines";
import type { FlowStage, PlacedElement, RoundFile } from "./types";

export type Vec2 = [number, number];

/** Where a stream starts or ends: a line's machines, a legacy line, a dock, storage. */
export interface Port {
  x: number;
  z: number;
  zoneId: string | null;
  row: number; // -1: a dock outside the building (already in its aisle)
  aisle: number; // z of the aisle in front of the port's row
  tone: Tone;
}

export interface FlowSegment {
  key: string;
  from: FlowStage;
  to: FlowStage;
  path: Vec2[]; // smoothed polyline on the floor
  length: number;
  tons: number;
  count: number; // particles on the segment
  tone: Tone;
  bottleneck: boolean; // the segment feeds the round's bottleneck
}

/** Particles per ton and metre: density along a stream is proportional to its tons. */
export const DENSITY = 0.014;
export const MAX_PER_SEGMENT = 1200;
export const FLOW_HEIGHT = 0.9;
const CORNER = 2.5; // radius of the rounded corners, m
const DOCK_OUT = 5; // docks stand this far outside the end walls

export function particleCount(tons: number, length: number): number {
  if (!(tons > 0) || !(length > 0)) return 0;
  return Math.min(MAX_PER_SEGMENT, Math.max(1, Math.round(tons * DENSITY * length)));
}

function rowOf(layout: SceneLayout, zoneId: string | null, row: number): Row | undefined {
  return zoneId ? layout.rows.get(zoneId)?.[row] : undefined;
}

function portFrom(layout: SceneLayout, boxes: PlacedBox[], tone: Tone): Port | null {
  const first = boxes[0];
  if (!first) return null;
  const x = boxes.reduce((s, b) => s + b.x, 0) / boxes.length;
  const z = boxes.reduce((s, b) => s + b.z, 0) / boxes.length;
  const row = Math.max(...boxes.map((b) => b.row));
  const aisle = rowOf(layout, first.zoneId, row)?.aisle ?? first.z + first.d / 2 + 2;
  return { x, z, zoneId: first.zoneId, row, aisle, tone };
}

/** The ports of each stage in the round: per line for new equipment. */
export function stagePorts(
  layout: SceneLayout,
  round: RoundFile,
  elements: PlacedElement[],
): Map<string, Port[]> {
  const ports = new Map<string, Port[]>();
  const status = new Map(round.derived.machines.map((m) => [m.id, m.status]));
  const lines = lineNumbers(round);
  const boxes = (pred: (e: PlacedElement) => boolean) =>
    elements
      .filter(pred)
      .map((e) => layout.items.get(e.id))
      .filter((b): b is PlacedBox => b !== undefined);

  for (const f of round.derived.flow) {
    if (!f.has_lines) continue;
    const step = round.report.steps.find((s) => s.stage === f.stage);
    if (step?.equipment === "legacy") {
      const p = portFrom(layout, boxes((e) => e.kind === "legacy" && e.stage === f.stage), "legacy");
      if (p) ports.set(f.stage, [p]);
    } else if (step?.equipment === "new") {
      const machines = elements.filter(
        (e): e is Extract<PlacedElement, { kind: "machine" }> =>
          e.kind === "machine" && e.stage === f.stage,
      );
      const working = machines.filter((m) => status.get(m.id) === "operational");
      const byLine = new Map<string, PlacedElement[]>();
      for (const m of working.length ? working : machines) {
        const key = m.line_id ?? m.id;
        byLine.set(key, [...(byLine.get(key) ?? []), m]);
      }
      const linePorts = [...byLine.entries()]
        .sort(([a], [b]) => (lines.get(a) ?? 9) - (lines.get(b) ?? 9) || a.localeCompare(b))
        .map(([lineId, ms]) =>
          portFrom(layout, boxes((e) => ms.includes(e)), lineTone(lines.get(lineId))),
        )
        .filter((p): p is Port => p !== null);
      if (linePorts.length) ports.set(f.stage, linePorts);
    }
  }

  // Storage: its buffers if any; else a point in the aisle between pelleting and coating.
  const stores = boxes(
    (e) => e.kind === "buffer" && (e.from_stage === "pelleting" || e.to_stage === "coating"),
  );
  const pel = ports.get("pelleting")?.[0];
  const coat = ports.get("coating")?.[0];
  const store = portFrom(layout, stores, "neutral");
  if (store) ports.set("storage", [store]);
  else if (pel) {
    const x = coat && coat.zoneId === pel.zoneId ? (pel.x + coat.x) / 2 : pel.x + 6;
    ports.set("storage", [{ ...pel, x, z: pel.aisle, tone: "neutral" }]);
  } else if (coat) {
    ports.set("storage", [{ ...coat, x: coat.x - 6, z: coat.aisle, tone: "neutral" }]);
  }

  // Docks at the end walls, in the aisle of the first and the last step that ran.
  const ran = round.derived.flow.filter((f) => f.has_lines && ports.has(f.stage));
  const first = ran[0] ? ports.get(ran[0].stage)![0]! : undefined;
  const last = ran.length ? ports.get(ran[ran.length - 1]!.stage)![0]! : undefined;
  const { left, right } = layout.ends;
  if (first) {
    ports.set("raw_receipt", [
      { x: left - DOCK_OUT, z: first.aisle, zoneId: first.zoneId, row: -1, aisle: first.aisle, tone: "neutral" },
    ]);
  }
  if (last) {
    const x = Math.abs(last.x - left) <= Math.abs(last.x - right) ? left - DOCK_OUT : right + DOCK_OUT;
    ports.set("shipping", [
      { x, z: last.aisle, zoneId: last.zoneId, row: -1, aisle: last.aisle, tone: "neutral" },
    ]);
  }
  return ports;
}

// ------------------------------------------------------------------ routing

/** The x of the corridor at the border between two zones. */
function corridor(layout: SceneLayout, a: Port, b: Port): number {
  const za = layout.zones.find((z) => z.element.id === a.zoneId)?.rect;
  const zb = layout.zones.find((z) => z.element.id === b.zoneId)?.rect;
  if (!za || !zb) return (a.x + b.x) / 2;
  const aRight = za.x + za.w / 2;
  const bRight = zb.x + zb.w / 2;
  if (aRight <= zb.x - zb.w / 2 + 0.5) return aRight;
  if (bRight <= za.x - za.w / 2 + 0.5) return bRight;
  return (a.x + b.x) / 2;
}

function simplify(points: Vec2[]): Vec2[] {
  const out: Vec2[] = [];
  for (const p of points) {
    const q = out[out.length - 1];
    if (q && Math.hypot(p[0] - q[0], p[1] - q[1]) < 0.05) continue;
    out.push(p);
  }
  // Drop middle points on a straight line.
  return out.filter((p, i) => {
    const a = out[i - 1];
    const b = out[i + 1];
    if (!a || !b) return true;
    const cross = (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0]);
    return Math.abs(cross) > 1e-6;
  });
}

/** The corners of a stream from one port to the next, along the aisles. */
export function route(layout: SceneLayout, a: Port, b: Port): Vec2[] {
  const pts: Vec2[] = [[a.x, a.z]];
  if (a.zoneId === b.zoneId || a.zoneId === null || b.zoneId === null) {
    const z = a.row === -1 ? a.aisle : b.row === -1 ? b.aisle : a.row <= b.row ? a.aisle : b.aisle;
    pts.push([a.x, z], [b.x, z]);
  } else {
    const xc = corridor(layout, a, b);
    pts.push([a.x, a.aisle], [xc, a.aisle], [xc, b.aisle], [b.x, b.aisle]);
  }
  pts.push([b.x, b.z]);
  return simplify(pts);
}

/** Round the corners of a polyline (quadratic curves), as a dense polyline. */
export function smooth(points: Vec2[], radius = CORNER): Vec2[] {
  if (points.length < 3) return points;
  const out: Vec2[] = [points[0]!];
  for (let i = 1; i < points.length - 1; i++) {
    const p0 = points[i - 1]!;
    const p1 = points[i]!;
    const p2 = points[i + 1]!;
    const d1 = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
    const d2 = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
    const r = Math.min(radius, d1 / 2, d2 / 2);
    const a: Vec2 = [p1[0] + ((p0[0] - p1[0]) / d1) * r, p1[1] + ((p0[1] - p1[1]) / d1) * r];
    const b: Vec2 = [p1[0] + ((p2[0] - p1[0]) / d2) * r, p1[1] + ((p2[1] - p1[1]) / d2) * r];
    out.push(a);
    for (let k = 1; k < 6; k++) {
      const t = k / 6;
      const u = 1 - t;
      out.push([
        u * u * a[0] + 2 * u * t * p1[0] + t * t * b[0],
        u * u * a[1] + 2 * u * t * p1[1] + t * t * b[1],
      ]);
    }
    out.push(b);
  }
  out.push(points[points.length - 1]!);
  return out;
}

export function pathLength(path: Vec2[]): number {
  let total = 0;
  for (let i = 1; i < path.length; i++) {
    total += Math.hypot(path[i]![0] - path[i - 1]![0], path[i]![1] - path[i - 1]![1]);
  }
  return total;
}

// ------------------------------------------------------------------ segments

/**
 * The streams of the round in flow order. A step's inflow is its ``tons_in``; a stage
 * without lines (storage, shipping) receives what the step before it put out. An
 * optional step (steeping) takes only the lots that need it: they go through it and
 * join the next step, and the rest bypass it. Between two steps with two lines each,
 * line 1 feeds line 1 and line 2 feeds line 2; otherwise the tons are shared.
 */
export function flowSegments(
  layout: SceneLayout,
  round: RoundFile,
  ports: Map<string, Port[]>,
): FlowSegment[] {
  const steps = new Map(round.report.steps.map((s) => [s.stage, s]));
  const tonsIn = (s: FlowStage) => steps.get(s)?.tons_in ?? 0;
  const tonsOut = (s: FlowStage) => steps.get(s)?.tons_out ?? 0;
  const segments: FlowSegment[] = [];
  const add = (from: FlowStage, to: FlowStage, tons: number) => {
    const src = ports.get(from);
    const dst = ports.get(to);
    if (!src?.length || !dst?.length || !(tons > 0)) return;
    const n = Math.max(src.length, dst.length);
    for (let k = 0; k < n; k++) {
      const a = src[Math.min(k, src.length - 1)]!;
      const b = dst[Math.min(k, dst.length - 1)]!;
      const path = smooth(route(layout, a, b));
      const length = pathLength(path);
      const share = tons / n;
      segments.push({
        key: `${from}>${to}#${k}@${Math.round(a.x)},${Math.round(b.x)}`,
        from,
        to,
        path,
        length,
        tons: share,
        count: particleCount(share, length),
        tone: b.tone !== "neutral" ? b.tone : a.tone,
        bottleneck: round.report.bottleneck === to,
      });
    }
  };

  const flow = round.derived.flow;
  if (flow.length === 0) return segments;
  let prev = flow[0]!;
  let optional: FlowStage[] = [];
  for (const f of flow.slice(1)) {
    if (f.optional) {
      add(prev.stage, f.stage, tonsIn(f.stage));
      optional.push(f.stage);
      continue;
    }
    let inflow = f.has_lines ? tonsIn(f.stage) : tonsOut(prev.stage);
    for (const o of optional) {
      add(o, f.stage, tonsOut(o));
      inflow -= tonsOut(o);
    }
    add(prev.stage, f.stage, Math.max(0, inflow));
    prev = f;
    optional = [];
  }
  return segments;
}
