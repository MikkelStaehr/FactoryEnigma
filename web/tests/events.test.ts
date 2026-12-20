import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { EVENT_LABEL, eventText } from "@/lib/events";

// One detail per kind, written as the simulator writes it (sim/src/ubs_sim/engine).
const SAMPLES: [string, string, string, string, string][] = [
  // kind, subject, English detail, Danish subject, Danish detail
  ["breakdown", "M-CLN-1", "L-M-CLN-1 stopped for 3.2 h", "M-CLN-1", "Linje L-M-CLN-1 stod stille i 3,2 timer"],
  [
    "breakdown",
    "M-GRD-1",
    "legacy:grinding stopped for 12.0 h",
    "M-GRD-1",
    "Den eksisterende linje til slibning stod stille i 12,0 timer",
  ],
  [
    "delivery_delay",
    "M-GRD-1",
    "delivery moved from round 5 to round 6",
    "M-GRD-1",
    "Leveringen er flyttet fra runde 5 til runde 6",
  ],
  [
    "install_moved",
    "M-GRD-1",
    "installation moved to round 6 (delivery)",
    "M-GRD-1",
    "Installationen er flyttet til runde 6, fordi leveringen er forsinket",
  ],
  [
    "price_overrun",
    "M-CLN-1",
    "machine M-CLN-1 (Demo fine cleaner 4 t/h): final price EUR 606,932, 21% over the estimate of EUR 500,000 (low confidence)",
    "M-CLN-1",
    "Maskine M-CLN-1 (Demo fine cleaner 4 t/h): endelig pris 606.932 EUR, 21 % over overslaget på 500.000 EUR (lav sikkerhed)",
  ],
  [
    "price_overrun",
    "B-2",
    "building B-2: final price EUR 2,100,000, 5% over the estimate of EUR 2,000,000 (medium confidence); EUR 40,000 not booked: the budget is used up",
    "B-2",
    "Bygning B-2: endelig pris 2.100.000 EUR, 5 % over overslaget på 2.000.000 EUR (middel sikkerhed); 40.000 EUR er ikke bogført, fordi budgettet er brugt op",
  ],
  [
    "sickness",
    "pelleting",
    "3 line-day(s) without enough operators",
    "Pillering",
    "3 linjedage uden nok operatører",
  ],
  ["sickness", "coating", "1 line-day(s) without enough operators", "Coating", "1 linjedag uden nok operatører"],
  [
    "no_buffer",
    "grinding",
    "no buffer after grinding for the germination hold; the step is blocked",
    "Slibning",
    "Ingen buffer efter slibning til partierne, mens spiretesten står på; trinnet er blokeret",
  ],
  [
    "waiting_for_utilities",
    "M-GRD-1",
    "commissioned but short of power, compressed_air, heat",
    "M-GRD-1",
    "Installeret, men mangler el, trykluft og varme",
  ],
  [
    "raw_write_off",
    "campaign 1",
    "2 lot(s), 1,234.5 raw t not pelleted before campaign 2's raw seed arrived",
    "Kampagne 1",
    "2 partier, 1.234,5 t råvare blev ikke pilleret, før råvaren til kampagne 2 kom",
  ],
  [
    "end_of_game_write_off",
    "campaign 3",
    "1 lot(s), 80.0 raw t not pelleted when the game ended",
    "Kampagne 3",
    "1 parti, 80,0 t råvare var ikke pilleret, da spillet sluttede",
  ],
  [
    "forced_legacy_removal",
    "cleaning_calibration",
    "legacy cleaning_calibration removed in round 19: no removal was scheduled by the deadline (round 19)",
    "Rensning og kalibrering",
    "Den eksisterende linje til rensning og kalibrering er fjernet i runde 19: ingen fjernelse var planlagt inden fristen (runde 19)",
  ],
  [
    "below_germination",
    "germination tests",
    "below the minimum germination for sale, stopped: after cleaning_calibration: 2 lot(s), 45.0 raw t; after pelleting: 1 lot(s), 20.5 raw t",
    "Spiretest",
    "Under spireminimum for salg; standset efter rensning og kalibrering: 2 partier, 45,0 t råvare; efter pillering: 1 parti, 20,5 t råvare",
  ],
  [
    "raw_unprocessed",
    "campaign 2",
    "3 lot(s), 310.0 harvested t never entered processing in the campaign; their purchase is booked as raw material (EUR 930,000)",
    "Kampagne 2",
    "3 partier, 310,0 høstede t kom aldrig i proces i kampagnen; indkøbet er bogført som råvare (930.000 EUR)",
  ],
];

describe("eventText", () => {
  it.each(SAMPLES)("translates %s: %s", (kind, subject, detail, daSubject, daDetail) => {
    const text = eventText({ kind, subject, detail });
    expect(text.label).toBe(EVENT_LABEL[kind]);
    expect(text.subject).toBe(daSubject);
    expect(text.detail).toBe(daDetail);
    expect(text.translated).toBe(true);
  });

  it("covers every kind the simulator can report", () => {
    const report = readFileSync(
      new URL("../../sim/src/ubs_sim/engine/report.py", import.meta.url),
      "utf8",
    );
    const block = report.match(/class SimEvent\(ReportModel\):\s+kind: Literal\[([^\]]+)\]/);
    expect(block).not.toBeNull();
    const kinds = [...block![1]!.matchAll(/"(\w+)"/g)].map((m) => m[1]!);
    expect(kinds.length).toBeGreaterThan(10);
    expect(new Set(kinds)).toEqual(new Set(Object.keys(EVENT_LABEL)));
    expect(new Set(SAMPLES.map((s) => s[0]))).toEqual(new Set(kinds));
  });

  it("keeps a sentence it does not recognise, and shows an unknown kind as it is", () => {
    const changed = eventText({ kind: "breakdown", subject: "M-1", detail: "the line broke" });
    expect(changed).toEqual({
      label: "Nedbrud",
      subject: "M-1",
      detail: "the line broke",
      translated: false,
    });
    const unknown = eventText({ kind: "meteor_strike", subject: "B-MAIN", detail: "a meteor hit" });
    expect(unknown).toEqual({
      label: "meteor_strike",
      subject: "B-MAIN",
      detail: "a meteor hit",
      translated: false,
    });
  });
});
