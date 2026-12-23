/**
 * The seed flow of a round: streams between the equipment that ran each step, one per
 * line, each carrying its share of the tons that moved in the round (from the round
 * report), shown as particles.
 *
 * The streams run in the free floor of the building: out of a machine's front into the
 * aisle in front of its row, along the aisles and through the gaps between machines,
 * and into the next machine's front. They are routed on a 1 m grid (A*, few turns)
 * around every element standing in the round, kept off the walls, and start and end
 * at a door in the end wall for the docks. Corners are rounded.
 */

import type { PlacedBox, Rect, SceneLayout } from "./layout";
import { lineNumbers, lineTone, type Tone } from "./lines";
import { visualStatus } from "./status";
import type { FlowStage, PlacedElement, RoundFile } from "./types";

export type Vec2 = [number, number];

/** Where a stream starts or ends: a line's machine, a legacy line, a buffer, a dock.
 * (x, z) is the door in the aisle in front of it; ``face`` the point on its front. */
export interface Port {
  x: number;
  z: number;
  zoneId: string | null;
  row: number; // -1: a dock at an end wall
  aisle: number; // z of the aisle in front of the port's row
  tone: Tone;
  face?: Vec2;
  buildingId?: string | null;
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
const CORNER = 1.5; // radius of the rounded corners, m
/** Streams keep this far from equipment (m), and further from the walls. */
export const CLEARANCE = 0.9;
const WALL_CLEAR = 1.5;
const DOOR_OUT = CLEARANCE + 0.7; // a machine's door: this far in front of its face
const CELL = 1; // the routing grid, m
const TURN = 4; // a turn costs this many cells: few, tidy corners

export function particleCount(tons: number, length: number): number {
  if (!(tons > 0) || !(length > 0)) return 0;
  return Math.min(MAX_PER_SEGMENT, Math.max(1, Math.round(tons * DENSITY * length)));
}

/** The door of a box: in the aisle in front of it (behind it in the overflow row). */
function portOf(b: PlacedBox, tone: Tone, layout: SceneLayout): Port {
  const sign = b.door === "front" ? 1 : -1;
  const faceZ = b.z + (sign * b.d) / 2;
  const row = b.zoneId ? layout.rows.get(b.zoneId)?.[b.row] : undefined;
  return {
    x: b.x,
    z: faceZ + sign * DOOR_OUT,
    zoneId: b.zoneId,
    row: b.row,
    aisle: row?.aisle ?? faceZ + sign * 2,
    tone,
    face: [b.x, faceZ],
    buildingId: b.buildingId,
  };
}

/** The port of a group of boxes: the largest one's door. */
function portFrom(layout: SceneLayout, boxes: PlacedBox[], tone: Tone): Port | null {
  const main = [...boxes].sort((a, b) => b.w * b.d - a.w * a.d)[0];
  return main ? portOf(main, tone, layout) : null;
}

/** The machines that ran a step's lines: its process machines, those installed first
 * (operational or down in the round), else all of them. Sensors, kits and gateways
 * on a line are not where the seed goes. */
function lineMachines(
  elements: PlacedElement[],
  stage: FlowStage,
  status: Map<string, string>,
  down: Set<string>,
) {
  const machines = elements.filter(
    (e): e is Extract<PlacedElement, { kind: "machine" }> =>
      e.kind === "machine" && e.stage === stage && e.category === "process",
  );
  const working = machines.filter((m) => status.get(m.id) === "operational" || down.has(m.id));
  return working.length ? working : machines;
}

/** The ports of each stage in the round: per line for new equipment. */
export function stagePorts(
  layout: SceneLayout,
  round: RoundFile,
  elements: PlacedElement[],
): Map<string, Port[]> {
  const ports = new Map<string, Port[]>();
  const status = new Map(round.derived.machines.map((m) => [m.id, m.status]));
  const down = new Set(round.derived.machines.filter((m) => m.down).map((m) => m.id));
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
      const byLine = new Map<string, PlacedElement[]>();
      for (const m of lineMachines(elements, f.stage, status, down)) {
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

  // Storage: its buffer if any (the one standing in the round); else the stream goes
  // straight from pelleting to coating.
  const shown = (e: PlacedElement) => visualStatus(e, round) !== "absent";
  const stores = boxes(
    (e) => e.kind === "buffer" && shown(e) && (e.from_stage === "pelleting" || e.to_stage === "coating"),
  );
  const pel = ports.get("pelleting")?.[0];
  const store = portFrom(layout, stores, "neutral");
  if (store) ports.set("storage", [store]);
  else if (pel) ports.set("storage", [{ ...pel, tone: "neutral" }]);

  // Docks: a door in the building's end wall, level with the first and the last step.
  const ran = round.derived.flow.filter((f) => f.has_lines && ports.has(f.stage));
  const first = ran[0] ? ports.get(ran[0].stage)![0]! : undefined;
  const last = ran.length ? ports.get(ran[ran.length - 1]!.stage)![0]! : undefined;
  const { left, right } = layout.ends;
  const dock = (x: number, at: Port): Port => ({
    x,
    z: at.z,
    zoneId: at.zoneId,
    row: -1,
    aisle: at.z,
    tone: "neutral",
    face: [x < at.x ? left : right, at.z],
    buildingId: at.buildingId,
  });
  if (first) ports.set("raw_receipt", [dock(left + WALL_CLEAR + 0.5, first)]);
  if (last) {
    const nearLeft = Math.abs(last.x - left) <= Math.abs(last.x - right);
    ports.set("shipping", [dock(nearLeft ? left + WALL_CLEAR + 0.5 : right - WALL_CLEAR - 0.5, last)]);
  }
  return ports;
}

// ------------------------------------------------------------------ routing

/** The free floor of a building in a round, as a grid: false where equipment stands
 * (with a clearance) or near the walls. */
export interface FloorGrid {
  x0: number;
  z0: number;
  nx: number;
  nz: number;
  free: Uint8Array;
}

export function floorGrid(building: Rect, obstacles: Rect[]): FloorGrid {
  const x0 = building.x - building.w / 2;
  const z0 = building.z - building.d / 2;
  const nx = Math.max(1, Math.round(building.w / CELL));
  const nz = Math.max(1, Math.round(building.d / CELL));
  const free = new Uint8Array(nx * nz);
  for (let j = 0; j < nz; j++) {
    for (let i = 0; i < nx; i++) {
      const x = x0 + (i + 0.5) * CELL;
      const z = z0 + (j + 0.5) * CELL;
      const wall =
        x - x0 < WALL_CLEAR || x0 + building.w - x < WALL_CLEAR || z - z0 < WALL_CLEAR || z0 + building.d - z < WALL_CLEAR;
      free[j * nx + i] = wall ? 0 : 1;
    }
  }
  for (const o of obstacles) {
    const i0 = Math.floor((o.x - o.w / 2 - CLEARANCE - x0) / CELL);
    const i1 = Math.ceil((o.x + o.w / 2 + CLEARANCE - x0) / CELL) - 1;
    const j0 = Math.floor((o.z - o.d / 2 - CLEARANCE - z0) / CELL);
    const j1 = Math.ceil((o.z + o.d / 2 + CLEARANCE - z0) / CELL) - 1;
    for (let j = Math.max(0, j0); j <= Math.min(nz - 1, j1); j++) {
      for (let i = Math.max(0, i0); i <= Math.min(nx - 1, i1); i++) free[j * nx + i] = 0;
    }
  }
  return { x0, z0, nx, nz, free };
}

function cellOf(g: FloorGrid, p: Vec2): [number, number] {
  return [
    Math.min(g.nx - 1, Math.max(0, Math.floor((p[0] - g.x0) / CELL))),
    Math.min(g.nz - 1, Math.max(0, Math.floor((p[1] - g.z0) / CELL))),
  ];
}

/** The free cell nearest to ``p`` (a door may touch a neighbour's clearance). */
function nearestFree(g: FloorGrid, p: Vec2): number | null {
  const [ci, cj] = cellOf(g, p);
  for (let r = 0; r < Math.max(g.nx, g.nz); r++) {
    let best: number | null = null;
    let bestD = Infinity;
    for (let j = cj - r; j <= cj + r; j++) {
      for (let i = ci - r; i <= ci + r; i++) {
        if (i < 0 || j < 0 || i >= g.nx || j >= g.nz) continue;
        if (Math.max(Math.abs(i - ci), Math.abs(j - cj)) !== r || !g.free[j * g.nx + i]) continue;
        const d = Math.hypot(i - ci, j - cj);
        if (d < bestD) [best, bestD] = [j * g.nx + i, d];
      }
    }
    if (best !== null) return best;
  }
  return null;
}

const DIRS: [number, number][] = [
  [1, 0],
  [-1, 0],
  [0, 1],
  [0, -1],
];

/** A* over the grid's free cells, four directions, a turn costing ``TURN`` cells. */
function astar(g: FloorGrid, start: number, goal: number): number[] | null {
  const n = g.nx * g.nz;
  const cost = new Float64Array(n * 4).fill(Infinity);
  const from = new Int32Array(n * 4).fill(-1);
  const gi = goal % g.nx;
  const gj = Math.floor(goal / g.nx);
  const heap: [number, number][] = []; // [f, state]
  const push = (f: number, st: number) => {
    heap.push([f, st]);
    let k = heap.length - 1;
    while (k > 0) {
      const up = (k - 1) >> 1;
      if (heap[up]![0] <= heap[k]![0]) break;
      [heap[up], heap[k]] = [heap[k]!, heap[up]!];
      k = up;
    }
  };
  const pop = (): [number, number] => {
    const top = heap[0]!;
    const end = heap.pop()!;
    if (heap.length) {
      heap[0] = end;
      let k = 0;
      for (;;) {
        const l = 2 * k + 1;
        const r = l + 1;
        let m = k;
        if (l < heap.length && heap[l]![0] < heap[m]![0]) m = l;
        if (r < heap.length && heap[r]![0] < heap[m]![0]) m = r;
        if (m === k) break;
        [heap[m], heap[k]] = [heap[k]!, heap[m]!];
        k = m;
      }
    }
    return top;
  };
  const h = (c: number) => Math.abs((c % g.nx) - gi) + Math.abs(Math.floor(c / g.nx) - gj);
  for (let d = 0; d < 4; d++) {
    cost[start * 4 + d] = 0;
    push(h(start), start * 4 + d);
  }
  while (heap.length) {
    const [f, st] = pop();
    const c = st >> 2;
    const d = st & 3;
    if (f - h(c) > cost[st]! + 1e-9) continue;
    if (c === goal) {
      const cells: number[] = [];
      for (let s2 = st; s2 !== -1; s2 = from[s2]!) cells.push(s2 >> 2);
      return cells.reverse();
    }
    const ci = c % g.nx;
    const cj = Math.floor(c / g.nx);
    for (let nd = 0; nd < 4; nd++) {
      const [di, dj] = DIRS[nd]!;
      const ni = ci + di;
      const nj = cj + dj;
      if (ni < 0 || nj < 0 || ni >= g.nx || nj >= g.nz) continue;
      const nc = nj * g.nx + ni;
      if (!g.free[nc] && nc !== goal) continue;
      const ns = nc * 4 + nd;
      const next = cost[st]! + 1 + (nd === d ? 0 : TURN);
      if (next < cost[ns]!) {
        cost[ns] = next;
        from[ns] = st;
        push(next + h(nc), ns);
      }
    }
  }
  return null;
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

/** The building a stream runs in, and the free floor of it in the round. */
export interface Floor {
  rect: Rect;
  grid: FloorGrid;
}

/**
 * The corners of a stream from one port to the next: out of the first one's front to
 * its door, through the free floor, and into the next one's front. Without a floor
 * (the ports in no building), along the aisles as before.
 */
export function route(layout: SceneLayout, a: Port, b: Port, floor?: Floor): Vec2[] {
  if (floor) {
    const g = floor.grid;
    const s = nearestFree(g, [a.x, a.z]);
    const t = nearestFree(g, [b.x, b.z]);
    const cells = s !== null && t !== null ? astar(g, s, t) : null;
    if (cells) {
      const mid: Vec2[] = cells.map((c) => [
        g.x0 + ((c % g.nx) + 0.5) * CELL,
        g.z0 + (Math.floor(c / g.nx) + 0.5) * CELL,
      ]);
      // Step from the doors onto the grid along the door's own axis, so the stub out
      // of a machine stays straight.
      const pts: Vec2[] = [];
      if (a.face) pts.push(a.face);
      pts.push([a.x, a.z]);
      const m0 = mid[0]!;
      if (Math.abs(m0[0] - a.x) > 1e-6 && Math.abs(m0[1] - a.z) > 1e-6) pts.push([a.x, m0[1]]);
      pts.push(...mid);
      const m1 = mid[mid.length - 1]!;
      if (Math.abs(m1[0] - b.x) > 1e-6 && Math.abs(m1[1] - b.z) > 1e-6) pts.push([b.x, m1[1]]);
      pts.push([b.x, b.z]);
      if (b.face) pts.push(b.face);
      return simplify(pts);
    }
  }
  return aisleRoute(layout, a, b);
}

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

/** The fallback: along the aisle of the earlier row, down the zone border between zones. */
export function aisleRoute(layout: SceneLayout, a: Port, b: Port): Vec2[] {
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

/** The free floor of each building in the round: everything standing in it is in the
 * way (ghosts too), except what is mounted on a machine; so are the zones' label
 * corners, which stay clear for the labels. */
export function roundFloors(layout: SceneLayout, round: RoundFile): Map<string, Floor> {
  const floors = new Map<string, Floor>();
  for (const b of layout.buildings) {
    const obstacles: Rect[] = [...layout.items.values()].filter(
      (box) => box.buildingId === b.element.id && !box.mountedOn && visualStatus(box.element, round) !== "absent",
    );
    for (const z of layout.zones) {
      const pad = layout.zoneLayouts.get(z.element.id)?.labelPad;
      if (pad && z.buildingId === b.element.id) obstacles.push(pad);
    }
    floors.set(b.element.id, { rect: b.rect, grid: floorGrid(b.rect, obstacles) });
  }
  return floors;
}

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
  const floors = roundFloors(layout, round);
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
      if (a.x === b.x && a.z === b.z) continue; // storage without a buffer: no stream
      const building = a.buildingId ?? b.buildingId;
      const floor = building && (b.buildingId ?? building) === building ? floors.get(building) : undefined;
      const path = smooth(route(layout, a, b, floor));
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
