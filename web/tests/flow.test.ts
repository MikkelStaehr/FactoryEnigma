import { describe, expect, it } from "vitest";

import {
  DENSITY,
  type FlowSegment,
  flowSegments,
  particleCount,
  route,
  smooth,
  stagePorts,
} from "@/lib/flow";
import { computeLayout } from "@/lib/layout";
import type { PlacedElement, RoundFile } from "@/lib/types";

import { manifest, round10 } from "./fixtures";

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
    expect(edges["pelleting>storage"]).toBe(527);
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

  it("follows the aisles: no stream runs through equipment other than its ends", () => {
    const boxes = [...layout.items.values()].filter((b) => b.zoneId !== null);
    for (const seg of segments) {
      const ends = new Set(
        boxes
          .filter((b) => {
            const stage = b.element.kind === "legacy" || b.element.kind === "machine" ? b.element.stage : null;
            return stage === seg.from || stage === seg.to;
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
          const hit = boxes.find(
            (b) =>
              !ends.has(b.id) &&
              Math.abs(x - b.x) < b.w / 2 - 0.2 &&
              Math.abs(z - b.z) < b.d / 2 - 0.2,
          );
          expect(hit?.id, `${seg.key} at (${x.toFixed(1)}, ${z.toFixed(1)})`).toBeUndefined();
        }
      }
    }
  });
});

describe("route", () => {
  it("runs along an aisle and rounds its corners", () => {
    const a = { x: -40, z: -20, zoneId: "Z-PROD", row: 0, aisle: -10, tone: "legacy" as const };
    const b = { x: 0, z: -20, zoneId: "Z-PROD", row: 0, aisle: -10, tone: "legacy" as const };
    expect(route(layout, a, b)).toEqual([
      [-40, -20],
      [-40, -10],
      [0, -10],
      [0, -20],
    ]);
    const path = smooth(route(layout, a, b));
    expect(path.length).toBeGreaterThan(4);
    expect(path[0]).toEqual([-40, -20]);
    expect(path[path.length - 1]).toEqual([0, -20]);
  });
});
