import { describe, expect, it } from "vitest";

import { zoneName } from "@/lib/labels";
import { elementTone, lineNumbers } from "@/lib/lines";
import { createViewStore } from "@/lib/store";
import type { PlacedElement } from "@/lib/types";

import { manifest, round10 } from "./fixtures";

describe("zoneName", () => {
  it("names zones in Danish by their kind, whatever the data calls them", () => {
    const zones = [
      { id: "Z-PROD", zone_kind: "production" },
      { id: "Z-WH", zone_kind: "warehouse" },
    ];
    expect(zones.map((z) => zoneName(z, zones))).toEqual(["Produktionshal", "Lager"]);
  });

  it("numbers zones of the same kind", () => {
    const zones = [
      { id: "Z-WH-B", zone_kind: "warehouse" },
      { id: "Z-WH-A", zone_kind: "warehouse" },
    ];
    expect(zones.map((z) => zoneName(z, zones))).toEqual(["Lager 2", "Lager 1"]);
  });
});

describe("line tones", () => {
  it("colours machines by their line's place in the step, legacy and shared apart", () => {
    const data = round10();
    data.state.process_steps = [
      { stage: "pelleting", lines: [{ id: "L-M-PEL-1" }, { id: "L-M-PEL-2" }], legacy: null },
    ];
    const lines = lineNumbers(data);
    const byId = (id: string) => manifest.elements.find((e) => e.id === id) as PlacedElement;
    expect(elementTone(byId("M-PEL-1"), lines)).toBe("line1");
    expect(elementTone(byId("M-PEL-2"), lines)).toBe("line2");
    expect(elementTone(byId("legacy:pelleting"), lines)).toBe("legacy");
    expect(elementTone(byId("U-PWR-1"), lines)).toBe("neutral");
    expect(elementTone(byId("M-COAT-1"), lines)).toBe("neutral"); // its line is not in the step
  });
});

describe("createViewStore", () => {
  it("starts at the round asked for in the address (so server and client agree)", () => {
    const store = createViewStore({ round: 10, selectedId: "M-PEL-1" });
    expect(store.getState().round).toBe(10);
    expect(store.getState().selectedId).toBe("M-PEL-1");
    expect(store.getState().rounds).toEqual({});
  });
});
