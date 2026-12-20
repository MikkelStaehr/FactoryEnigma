import { describe, expect, it } from "vitest";

import { DENSITY, flowSegments, particleCount, stageAnchors } from "@/lib/flow";
import { computeLayout } from "@/lib/layout";
import type { PlacedElement } from "@/lib/types";

import { manifest, round10 } from "./fixtures";

const layout = computeLayout(manifest);
const elements = manifest.elements.filter(
  (e): e is PlacedElement => e.kind !== "building" && e.kind !== "zone",
);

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
  const anchors = stageAnchors(layout, data, elements);
  const segments = flowSegments(data, anchors);
  const seg = (from: string, to: string) => segments.find((s) => s.from === from && s.to === to);

  it("anchors each stage at the equipment that ran it", () => {
    const legacy = layout.items.get("legacy:pelleting")!;
    expect(anchors.get("pelleting")?.[0]).toBeCloseTo(legacy.x);
    expect(anchors.get("raw_receipt")).toBeDefined();
    expect(anchors.get("storage")).toBeDefined();
  });

  it("carries each step's tons, and steeped lots join pelleting", () => {
    expect(seg("raw_receipt", "cleaning_calibration")?.tons).toBe(729);
    expect(seg("grinding", "steeping")?.tons).toBe(135);
    expect(seg("steeping", "pelleting")?.tons).toBe(130);
    expect(seg("grinding", "pelleting")?.tons).toBe(527 - 130); // the bypass
    expect(seg("pelleting", "storage")?.tons).toBe(527);
    expect(seg("storage", "coating")?.tons).toBe(909);
    expect(seg("palletizing", "shipping")?.tons).toBe(909);
  });

  it("marks the segment into the bottleneck", () => {
    const into = segments.filter((s) => s.bottleneck);
    expect(into.map((s) => s.to)).toEqual(["cleaning_calibration"]);
  });

  it("has no segment where no tons moved", () => {
    const off = round10();
    off.report.steps = off.report.steps.map((s) =>
      ["coating", "packing", "palletizing"].includes(s.stage) ? s : { ...s, tons_in: 0, tons_out: 0 },
    );
    const offSegments = flowSegments(off, stageAnchors(layout, off, elements));
    expect(offSegments.map((s) => `${s.from}>${s.to}`)).toEqual([
      "storage>coating",
      "coating>packing",
      "packing>palletizing",
      "palletizing>shipping",
    ]);
  });
});
