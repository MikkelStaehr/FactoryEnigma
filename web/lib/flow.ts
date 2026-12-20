/**
 * The seed flow of a round: segments between the stages' equipment, each carrying the
 * tons that moved along it in the round (from the round report), shown as particles.
 */

import type { SceneLayout } from "./layout";
import type { FlowStage, PlacedElement, RoundFile } from "./types";

export type Vec3 = [number, number, number];

export interface FlowSegment {
  from: FlowStage;
  to: FlowStage;
  a: Vec3;
  b: Vec3;
  tons: number;
  count: number; // particles on the segment
  bottleneck: boolean; // the segment feeds the round's bottleneck
}

/** Particles per ton and metre: density along a segment is proportional to its tons. */
export const DENSITY = 0.006;
export const MAX_PER_SEGMENT = 600;
const FLOW_HEIGHT = 1.6;

export function particleCount(tons: number, length: number): number {
  if (!(tons > 0) || !(length > 0)) return 0;
  return Math.min(MAX_PER_SEGMENT, Math.max(1, Math.round(tons * DENSITY * length)));
}

function centroid(points: [number, number][]): [number, number] | null {
  if (points.length === 0) return null;
  const x = points.reduce((s, p) => s + p[0], 0) / points.length;
  const z = points.reduce((s, p) => s + p[1], 0) / points.length;
  return [x, z];
}

/** Where each stage's flow starts and ends in the round: the equipment that worked. */
export function stageAnchors(
  layout: SceneLayout,
  round: RoundFile,
  elements: PlacedElement[],
): Map<FlowStage, Vec3> {
  const anchors = new Map<FlowStage, Vec3>();
  const at = (p: [number, number] | null, stage: FlowStage) => {
    if (p) anchors.set(stage, [p[0], FLOW_HEIGHT, p[1]]);
  };
  const statusOf = new Map(round.derived.machines.map((m) => [m.id, m]));
  const boxesOf = (pred: (e: PlacedElement) => boolean) =>
    elements
      .filter(pred)
      .map((e) => layout.items.get(e.id))
      .filter((b) => b !== undefined)
      .map((b) => [b.x, b.z] as [number, number]);

  for (const f of round.derived.flow) {
    const stage = f.stage;
    if (!f.has_lines) continue;
    const step = round.report.steps.find((s) => s.stage === stage);
    if (step?.equipment === "legacy") {
      at(centroid(boxesOf((e) => e.kind === "legacy" && e.stage === stage)), stage);
    } else if (step?.equipment === "new") {
      const working = boxesOf(
        (e) => e.kind === "machine" && e.stage === stage && statusOf.get(e.id)?.status === "operational",
      );
      at(
        centroid(working.length ? working : boxesOf((e) => e.kind === "machine" && e.stage === stage)),
        stage,
      );
    }
  }
  // The docks: on the back wall, behind the first and the last step that ran.
  const ran = round.derived.flow.filter((f) => f.has_lines && anchors.has(f.stage));
  const firstStep = ran[0] ? anchors.get(ran[0].stage) : undefined;
  const lastStep = ran.length ? anchors.get(ran[ran.length - 1]!.stage) : undefined;
  at([firstStep?.[0] ?? layout.docks.receipt[0], layout.docks.receipt[1]], "raw_receipt");
  at([lastStep?.[0] ?? layout.docks.shipping[0], layout.docks.shipping[1]], "shipping");
  // Storage: its buffers if any, else halfway between pelleting and coating.
  const stores = boxesOf(
    (e) => e.kind === "buffer" && (e.from_stage === "pelleting" || e.to_stage === "coating"),
  );
  const pel = anchors.get("pelleting");
  const coat = anchors.get("coating");
  if (stores.length) at(centroid(stores), "storage");
  else if (pel && coat) at([(pel[0] + coat[0]) / 2, (pel[2] + coat[2]) / 2], "storage");
  else if (pel ?? coat) at([(pel ?? coat)![0], (pel ?? coat)![2] + 6], "storage");
  return anchors;
}

function dist(a: Vec3, b: Vec3): number {
  return Math.hypot(a[0] - b[0], a[2] - b[2]);
}

/**
 * The segments of the round in flow order. A step's inflow is its ``tons_in``; a
 * stage without lines (storage, shipping) receives what the step before it put out.
 * An optional step (steeping) takes only the lots that need it: they go through it and
 * join the next step, and the rest bypass it.
 */
export function flowSegments(round: RoundFile, anchors: Map<FlowStage, Vec3>): FlowSegment[] {
  const steps = new Map(round.report.steps.map((s) => [s.stage, s]));
  const tonsIn = (s: FlowStage) => steps.get(s)?.tons_in ?? 0;
  const tonsOut = (s: FlowStage) => steps.get(s)?.tons_out ?? 0;
  const segments: FlowSegment[] = [];
  const add = (from: FlowStage, to: FlowStage, tons: number) => {
    const a = anchors.get(from);
    const b = anchors.get(to);
    if (!a || !b || !(tons > 0)) return;
    segments.push({
      from,
      to,
      a,
      b,
      tons,
      count: particleCount(tons, dist(a, b)),
      bottleneck: round.report.bottleneck === to,
    });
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
