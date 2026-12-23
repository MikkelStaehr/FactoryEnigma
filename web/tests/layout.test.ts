import { describe, expect, it } from "vitest";

import { computeLayout, inside, LABEL_PAD, overlaps } from "@/lib/layout";

import { crowded, manifest } from "./fixtures";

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
        expect(b.scale).toBe(1);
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

describe("a zone without room for everything", () => {
  const m = crowded();
  const layout = computeLayout(m);
  const wh = layout.zones.find((z) => z.element.id === "Z-WH")!;
  const zl = layout.zoneLayouts.get("Z-WH")!;
  const inWh = [...layout.items.values()].filter((b) => b.zoneId === "Z-WH");

  it("never places anything outside the zone", () => {
    for (const zone of layout.zones) {
      for (const b of layout.items.values()) {
        if (b.zoneId === zone.element.id) expect(inside(b, zone.rect), b.id).toBe(true);
      }
    }
  });

  it("puts what has no room in the overflow row along the front wall, shrunk", () => {
    expect(zl.overflow).not.toBeNull();
    expect(inside(zl.overflow!, wh.rect)).toBe(true);
    expect(zl.overflow!.z + zl.overflow!.d / 2).toBeGreaterThan(wh.rect.z + wh.rect.d / 2 - 4);
    const over = inWh.filter((b) => b.overflow && !b.mountedOn);
    expect(over.map((b) => b.id).sort()).toEqual([...zl.overflowIds].sort());
    expect(over.length).toBeGreaterThan(0);
    for (const b of over) {
      expect(inside(b, zl.overflow!), b.id).toBe(true);
      expect(b.scale).toBeLessThan(1);
      expect(b.door).toBe("back");
    }
  });

  it("fills the zone in the order the team ordered: the late ones have no room", () => {
    const first = (id: string) => m.elements.find((e) => e.id === id)!.first_round;
    const placed = inWh.filter((b) => !b.overflow && !b.mountedOn).map((b) => first(b.id));
    const over = inWh.filter((b) => b.overflow && !b.mountedOn).map((b) => first(b.id));
    expect(Math.min(...over)).toBeGreaterThanOrEqual(Math.min(...placed));
    expect(Math.max(...over)).toBe(Math.max(...placed, ...over)); // the last one ordered
  });

  it("keeps the floor free of overlaps and the label's corner free", () => {
    const floor = [...layout.items.values()].filter((b) => !b.mountedOn && b.zoneId);
    for (let i = 0; i < floor.length; i++) {
      for (let j = i + 1; j < floor.length; j++) {
        expect(overlaps(floor[i]!, floor[j]!), `${floor[i]!.id} / ${floor[j]!.id}`).toBe(false);
      }
    }
    for (const zone of layout.zones) {
      const pad = layout.zoneLayouts.get(zone.element.id)?.labelPad;
      if (!pad) continue;
      expect([pad.w, pad.d]).toEqual([LABEL_PAD.w, LABEL_PAD.d]);
      for (const b of floor) expect(overlaps(b, pad), `${b.id} in the label corner`).toBe(false);
    }
  });

  it("mounts a kit on the machine it monitors; small equipment elsewhere stands at cabinet size", () => {
    const kit = layout.items.get("M-CMK-PEL-1")!;
    const host = layout.items.get("M-PEL-1")!;
    expect(kit.mountedOn).toBe("M-PEL-1");
    expect(kit.y).toBe(host.h);
    expect(Math.abs(kit.x - host.x)).toBeLessThan(host.w / 2);
    const node = layout.items.get("M-NODE-PEL-1")!; // its line's machine stands in Z-WH
    expect(node.mountedOn).toBeNull();
    expect(node.zoneId).toBe("Z-PROD");
    expect(node.enlarged).toBe(true);
    expect(node.h).toBeGreaterThanOrEqual(1.8);
  });
});
