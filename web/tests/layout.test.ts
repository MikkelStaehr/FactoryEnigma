import { describe, expect, it } from "vitest";

import { computeLayout, inside, overlaps } from "@/lib/layout";

import { manifest } from "./fixtures";

describe("computeLayout", () => {
  const layout = computeLayout(manifest);

  it("splits the building into zones in proportion to their area", () => {
    const prod = layout.zones.find((z) => z.element.id === "Z-PROD")!;
    const wh = layout.zones.find((z) => z.element.id === "Z-WH")!;
    expect(prod.rect.w).toBeCloseTo(80);
    expect(wh.rect.w).toBeCloseTo(40);
    expect(prod.rect.d).toBe(60);
    const building = layout.buildings[0]!.rect;
    expect(inside(prod.rect, building)).toBe(true);
    expect(inside(wh.rect, building)).toBe(true);
    expect(overlaps(prod.rect, wh.rect)).toBe(false);
  });

  it("places every element of a zone inside it, without overlaps", () => {
    for (const zone of layout.zones) {
      const boxes = [...layout.items.values()].filter((b) => b.zoneId === zone.element.id);
      expect(boxes.length).toBeGreaterThan(0);
      for (const b of boxes) {
        expect(b.overflow).toBe(false);
        expect(inside(b, zone.rect)).toBe(true);
      }
      for (let i = 0; i < boxes.length; i++) {
        for (let j = i + 1; j < boxes.length; j++) {
          expect(overlaps(boxes[i]!, boxes[j]!), `${boxes[i]!.id} / ${boxes[j]!.id}`).toBe(false);
        }
      }
    }
  });

  it("keeps the flow order within a zone and puts utility units outside", () => {
    const cleaning = layout.items.get("legacy:cleaning_calibration")!;
    const palletizing = layout.items.get("legacy:palletizing")!;
    // Rows run from the back (-z) to the front; within a row from left to right.
    expect(cleaning.z < palletizing.z || cleaning.x < palletizing.x).toBe(true);
    const power = layout.items.get("U-PWR-1")!;
    expect(power.zoneId).toBeNull();
    expect(inside(power, layout.buildings[0]!.rect)).toBe(false);
    expect(Math.abs(power.z) < layout.plot.d / 2).toBe(true);
  });

  it("uses the spec's footprint for machines", () => {
    const pel = layout.items.get("M-PEL-1")!;
    expect([pel.w, pel.d].sort()).toEqual([15, 30]);
    expect(pel.h).toBe(6);
  });
});
