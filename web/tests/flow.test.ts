import { describe, expect, it } from "vitest";

import {
  aisleRoute,
  CLEARANCE,
  DENSITY,
  type FlowSegment,
  flowSegments,
  particleCount,
  smooth,
  stagePorts,
} from "@/lib/flow";
import { computeLayout, inside, type SceneLayout } from "@/lib/layout";
import type { Manifest, PlacedElement, RoundFile } from "@/lib/types";

import { crowded, crowdedRound, manifest, round10 } from "./fixtures";

const layout = computeLayout(manifest);
const elements = manifest.elements.filter(
  (e): e is PlacedElement => e.kind !== "building" && e.kind !== "zone",
);

function segmentsOf(data: RoundFile): FlowSegment[] {
  return flowSegments(layout, data, stagePorts(layout, data, elements));
}

/** Tons per stage-to-stage edge (summed over the lines). */
function tonsByEdge(segments: FlowSegment[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const s of segments) out[`${s.from}>${s.to}`] = (out[`${s.from}>${s.to}`] ?? 0) + s.tons;
  return out;
}

/** Round 10 with two new cleaning lines running instead of the legacy line. */
function twoCleaningLines(): RoundFile {
  const data = round10();
  data.report.steps = data.report.steps.map((s) =>
    s.stage === "cleaning_calibration" ? { ...s, equipment: "new", lines_running: 2 } : s,
  );
  data.derived.machines = ["M-CLN-1", "M-GRV-1"].map((id) => ({
    id,
    status: "operational" as const,
    down: false,
    delivery_round: 5,
    install_round: 5,
    ready_round: 7,
    short_of: [],
  }));
  data.state.process_steps = [
    { stage: "cleaning_calibration", lines: [{ id: "L-M-CLN-1" }, { id: "L-M-GRV-1" }], legacy: null },
  ];
  return data;
}

describe("particleCount", () => {
  it("is proportional to tons and length", () => {
    expect(particleCount(500, 40)).toBe(Math.round(500 * DENSITY * 40));
    expect(particleCount(1000, 40)).toBe(2 * particleCount(500, 40));
    expect(particleCount(0, 40)).toBe(0);
    expect(particleCount(1, 1)).toBe(1); // a trickle still shows
  });
});

describe("flowSegments", () => {
  const data = round10();
  const segments = segmentsOf(data);
  const edges = tonsByEdge(segments);

  it("carries each step's tons, and steeped lots join pelleting", () => {
    expect(edges["raw_receipt>cleaning_calibration"]).toBe(729);
    expect(edges["grinding>steeping"]).toBe(135);
    expect(edges["steeping>pelleting"]).toBe(130);
    expect(edges["grinding>pelleting"]).toBe(527 - 130); // the bypass
    // No storage buffer: the stream runs from pelleting straight to coating.
    expect(edges["pelleting>storage"]).toBeUndefined();
    expect(edges["storage>coating"]).toBe(909);
    expect(edges["palletizing>shipping"]).toBe(909);
  });

  it("marks the stream into the bottleneck, and legacy streams keep the patina", () => {
    expect(segments.filter((s) => s.bottleneck).map((s) => s.to)).toEqual(["cleaning_calibration"]);
    expect(new Set(segments.map((s) => s.tone))).toEqual(new Set(["legacy"]));
  });

  it("has no stream where no tons moved", () => {
    const off = round10();
    off.report.steps = off.report.steps.map((s) =>
      ["coating", "packing", "palletizing"].includes(s.stage) ? s : { ...s, tons_in: 0, tons_out: 0 },
    );
    expect(Object.keys(tonsByEdge(segmentsOf(off)))).toEqual([
      "storage>coating",
      "coating>packing",
      "packing>palletizing",
      "palletizing>shipping",
    ]);
  });

  it("gives each line its own stream in its colour", () => {
    const two = segmentsOf(twoCleaningLines());
    const intoCleaning = two.filter((s) => s.to === "cleaning_calibration");
    expect(intoCleaning.map((s) => s.tone)).toEqual(["line1", "line2"]);
    expect(intoCleaning.map((s) => s.tons)).toEqual([729 / 2, 729 / 2]);
    // Out of the two lines into the single legacy grinding line: two streams.
    expect(two.filter((s) => s.from === "cleaning_calibration")).toHaveLength(2);
  });

  it("runs in the free floor: no stream through equipment, none through the walls", () => {
    expectClearPaths(layout, manifest, data, segments);
  });
});

/** Every stream stays clear of the equipment standing in the round (but its own ends)
 * and inside the building; only its first and last stub touch its ends. */
function expectClearPaths(layout: SceneLayout, m: Manifest, data: RoundFile, segments: FlowSegment[]) {
  const shown = new Set([
    ...data.derived.machines.map((x) => x.id),
    ...data.derived.legacy.filter((x) => x.status !== "removed").map((x) => x.id),
    ...data.derived.buffers.map((x) => x.id),
    ...data.derived.utility_units.map((x) => x.id),
  ]);
  const boxes = [...layout.items.values()].filter((b) => b.zoneId !== null && !b.mountedOn && shown.has(b.id));
  const building = layout.buildings[0]!.rect;
  const pads = [...layout.zoneLayouts.values()].flatMap((z) => (z.labelPad ? [z.labelPad] : []));
  expect(segments.length).toBeGreaterThan(0);
  for (const seg of segments) {
    const ends = new Set(
      boxes
        .filter((b) => {
          const e = m.elements.find((x) => x.id === b.id) as PlacedElement;
          const stage = e.kind === "legacy" || e.kind === "machine" ? e.stage : null;
          const store = e.kind === "buffer" && (seg.from === "storage" || seg.to === "storage");
          // Without a storage buffer, storage is pelleting's own door.
          const viaPelleting = seg.from === "storage" && stage === "pelleting";
          return stage === seg.from || stage === seg.to || store || viaPelleting;
        })
        .map((b) => b.id),
    );
    for (let i = 1; i < seg.path.length; i++) {
      const [ax, az] = seg.path[i - 1]!;
      const [bx, bz] = seg.path[i]!;
      const steps = Math.max(1, Math.ceil(Math.hypot(bx - ax, bz - az) / 0.5));
      for (let k = 0; k <= steps; k++) {
        const x = ax + ((bx - ax) * k) / steps;
        const z = az + ((bz - az) * k) / steps;
        expect(inside({ x, z, w: 0, d: 0 }, building), `${seg.key} outside at (${x.toFixed(1)}, ${z.toFixed(1)})`).toBe(true);
        const hit = boxes.find(
          (b) =>
            !ends.has(b.id) &&
            Math.abs(x - b.x) < b.w / 2 + CLEARANCE / 2 &&
            Math.abs(z - b.z) < b.d / 2 + CLEARANCE / 2,
        );
        expect(hit?.id, `${seg.key} at (${x.toFixed(1)}, ${z.toFixed(1)})`).toBeUndefined();
        const pad = pads.find((p) => Math.abs(x - p.x) < p.w / 2 && Math.abs(z - p.z) < p.d / 2);
        expect(pad, `${seg.key} through a label corner at (${x.toFixed(1)}, ${z.toFixed(1)})`).toBeUndefined();
      }
    }
  }
}

describe("the seed flow in a crowded plant", () => {
  const m = crowded();
  const crowdedLayout = computeLayout(m);
  const data = crowdedRound(m);
  const placed = m.elements.filter((e): e is PlacedElement => e.kind !== "building" && e.kind !== "zone");
  const ports = stagePorts(crowdedLayout, data, placed);
  const segments = flowSegments(crowdedLayout, data, ports);

  it("goes into the process machines, not a gateway or a kit on the line", () => {
    const pel = ports.get("pelleting")!;
    expect(pel).toHaveLength(2);
    const pel1 = crowdedLayout.items.get("M-PEL-1")!;
    expect(pel[0]!.x).toBeCloseTo(pel1.x);
    expect(pel.every((p) => p.zoneId === "Z-WH")).toBe(true); // the gateway stands in Z-PROD
  });

  it("routes around the machines and silos, and never through a wall", () => {
    expectClearPaths(crowdedLayout, m, data, segments);
  });

  it("starts at a door in the end wall", () => {
    const raw = segments.find((s) => s.from === "raw_receipt")!;
    expect(raw.path[0]![0]).toBeCloseTo(crowdedLayout.ends.left);
  });
});

describe("aisleRoute", () => {
  it("runs along an aisle and rounds its corners (the fallback outside a building)", () => {
    const a = { x: -40, z: -20, zoneId: "Z-PROD", row: 0, aisle: -10, tone: "legacy" as const };
    const b = { x: 0, z: -20, zoneId: "Z-PROD", row: 0, aisle: -10, tone: "legacy" as const };
    expect(aisleRoute(layout, a, b)).toEqual([
      [-40, -20],
      [-40, -10],
      [0, -10],
      [0, -20],
    ]);
    const path = smooth(aisleRoute(layout, a, b));
    expect(path.length).toBeGreaterThan(4);
    expect(path[0]).toEqual([-40, -20]);
    expect(path[path.length - 1]).toEqual([0, -20]);
  });
});
