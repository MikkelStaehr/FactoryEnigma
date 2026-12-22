import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

import {
  ACTION_LABEL,
  buildIndex,
  type DecisionLogFile,
  elementHistory,
  figureName,
  filterOptions,
  itemStages,
  matches,
  NO_FILTER,
  payloadFigures,
  primaryElement,
  relatedElements,
  roundItems,
  type RoundLog,
  text,
  untranslated,
  whatText,
} from "@/lib/decisions";
import { fetchDecisions, hasDecisionLog } from "@/lib/data";
import { retroFlag, steeringVerdict } from "@/lib/decisions";
import type { Manifest } from "@/lib/types";

import { manifest } from "./fixtures";

const t = (original: string, translated: string | null = null) => ({ original, translated });

function round(r: number, parts: Partial<RoundLog>): RoundLog {
  return {
    format_version: 1,
    round: r,
    language: "da",
    mode: "full",
    mode_reason: "",
    cost_usd: 1.5,
    summary: null,
    last_round_review: null,
    decisions: [],
    rejections: [],
    steering: [],
    disagreements: [],
    research: [],
    estimates: [],
    sources: [],
    ubs_questions: [],
    retro: null,
    ...parts,
  };
}

const choice = { price: null, steering: null, alternatives: [], key_assumption: null };

const file: DecisionLogFile = {
  format_version: 1,
  run_id: "fixture",
  rounds: [
    round(2, {
      decisions: [
        {
          ...choice,
          seq: 0,
          action: "add_machine_spec",
          payload: {
            action: "add_machine_spec",
            spec: { id: "SPEC-M-PEL-1", model: "Pan line", stage: "pelleting", price_eur: { value: 3_500_000, estimate: "catalog", confidence: "low" } },
          },
          proposed_by: ["S-PE/P1"],
          detail: null,
          rationale: t("Needed to order.", "Nødvendig for at bestille."),
          controller: null,
        },
      ],
    }),
    round(4, {
      last_round_review: {
        expected: t("x"),
        happened: t("y"),
        assumptions: t("z"),
        adjust: t("w"),
      },
      decisions: [
        {
          ...choice,
          seq: 0,
          action: "order_machine",
          payload: { action: "order_machine", machine_id: "M-PEL-1", spec_id: "SPEC-M-PEL-1", zone_id: "Z-WH", line_id: "L-M-PEL-1" },
          proposed_by: ["S-PE/P3"],
          detail: "M-PEL-1 ordered",
          rationale: t("Pelleting is the bottleneck.", "Pillering er flaskehalsen."),
          controller: { approve: true, reason: t("Within budget and reserve.") },
          alternatives: [{ option: t("Wait"), why_not: t("Misses C2") }],
          key_assumption: { assumption: t("10 months lead time"), would_change_if: t("over 14 months") },
        },
      ],
      rejections: [
        {
          ...choice,
          seq: 1,
          by: "controller",
          action: "order_utility_unit",
          payload: { action: "order_utility_unit", unit: { id: "U-HEAT-1", kind: "heat" } },
          proposed_by: ["S-OT/P1"],
          reason: t("Heat demand unsourced.", "Varmebehovet er uden kilde."),
          proposal: null,
        },
      ],
      disagreements: [
        {
          index: 0,
          topic: t("Order M-PEL-1 now or later"),
          positions: [
            { agent: "S-PE", position: t("Wait for a datasheet.") },
            { agent: "S-PM", position: t("Every month counts.") },
          ],
          outcome: t("Ordered now."),
          winner: "S-PM",
          why: t("Lead time."),
        },
      ],
      research: [
        {
          task_id: "R1",
          agent: "S-OT",
          stage: "utilities",
          for_order: null,
          equipment: true,
          status: "found",
          what: t("Boiler price"),
          why: t("Heat"),
          result: t("EUR 180,000"),
          queries: ["boiler"],
          sources: [],
        },
      ],
    }),
  ],
};

const index = buildIndex(file, manifest);

describe("what an item is about", () => {
  it("relates an order to its own machine only, and a spec to the machines built from it", () => {
    const shared: Manifest = {
      ...manifest,
      elements: manifest.elements.map((e) =>
        e.kind === "machine" && e.id === "M-PEL-2" ? { ...e, spec_id: "SPEC-M-PEL-1" } : e,
      ),
    };
    const sharedIndex = buildIndex(file, shared);
    const [spec] = roundItems(file.rounds[0]!);
    const [, order] = roundItems(file.rounds[1]!);
    expect(relatedElements(order!, sharedIndex)).toEqual(["M-PEL-1"]);
    expect(relatedElements(spec!, sharedIndex).sort()).toEqual(["M-PEL-1", "M-PEL-2"]);
    expect(primaryElement(order!, sharedIndex)).toBe("M-PEL-1");
  });

  it("finds the machines a disagreement names, and the stages of an item", () => {
    const debate = roundItems(file.rounds[1]!).find((i) => i.kind === "debate")!;
    expect(relatedElements(debate, index)).toEqual(["M-PEL-1"]);
    const order = roundItems(file.rounds[1]!).find((i) => i.kind === "decision")!;
    expect(itemStages(order, index)).toEqual(["pelleting"]);
  });

  it("gives a machine its history: the spec, the order and the debate, oldest first", () => {
    const history = elementHistory("M-PEL-1", file, index);
    expect(history.map((h) => `${h.round}:${h.item.kind}`)).toEqual(["2:decision", "4:decision", "4:debate"]);
    expect(elementHistory("U-HEAT-1", file, index).map((h) => h.item.kind)).toEqual(["rejection"]);
  });
});

describe("the feed and its filters", () => {
  it("puts the look back first in its round", () => {
    expect(roundItems(file.rounds[1]!).map((i) => i.kind)).toEqual(["review", "decision", "rejection", "debate"]);
    expect(roundItems(file.rounds[1]!)[1]!.key).toBe("r04-d0");
  });

  it("filters by type, decision type, agent, stage and words", () => {
    const items = file.rounds.flatMap(roundItems);
    const keep = (f: Partial<typeof NO_FILTER>) =>
      items.filter((i) => matches(i, { ...NO_FILTER, ...f }, index, manifest)).map((i) => i.key);
    expect(keep({ type: "rejection" })).toEqual(["r04-x1"]);
    expect(keep({ type: "action:order_machine" })).toEqual(["r04-d0"]);
    expect(keep({ agent: "S-OT" })).toEqual(["r04-x1"]);
    expect(keep({ agent: "S-CTRL" })).toEqual(["r04-d0"]); // the controller assessed it
    expect(keep({ stage: "pelleting" })).toEqual(["r02-d0", "r04-d0", "r04-u0"]);
    expect(keep({ q: "flaskehalsen" })).toEqual(["r04-d0"]);
    expect(keep({ q: "m-pel-1 now" })).toEqual(["r04-u0"]);
    expect(keep({ type: "research" })).toEqual([]);
  });

  it("offers the choices the log holds", () => {
    const options = filterOptions(file, index);
    expect(options.kinds).toEqual(["decision", "rejection", "debate", "review", "research"]);
    expect(options.agents).toEqual(["S-CTRL", "S-OT", "S-PE", "S-PM"]);
    expect(options.stages[0]).toBe("pelleting");
  });
});

describe("texts and numbers", () => {
  it("shows the translation, and marks only English originals", () => {
    expect(text(t("Ordered.", "Bestilt."))).toBe("Bestilt.");
    expect(untranslated(t("Approved at the estimated price, with the reserve held."))).toBe(true);
    expect(untranslated(t("Teamet antager St1-støv og ingen zone."))).toBe(false);
    expect(untranslated(t("Ordered.", "Bestilt."))).toBe(false);
    expect(untranslated(t("Approved."), "en")).toBe(false);
  });

  it("names every decision type the simulator knows in Danish", () => {
    const source = readFileSync(new URL("../../sim/src/ubs_sim/engine/decisions.py", import.meta.url), "utf-8");
    const actions = [...source.matchAll(/action: Literal\["(\w+)"\]/g)].map((m) => m[1]!).sort();
    expect(actions.length).toBeGreaterThan(10);
    expect(Object.keys(ACTION_LABEL).sort()).toEqual(actions);
    for (const action of actions) expect(whatText(action, { action })).not.toBe(action);
  });

  it("says what a decision does", () => {
    const order = file.rounds[1]!.decisions[0]!;
    expect(whatText(order.action, order.payload, manifest)).toBe(
      "Bestil M-PEL-1 (SPEC-M-PEL-1) i lager på linje L-M-PEL-1",
    );
    expect(whatText("schedule_removal", { stage: "coating", removal_round: 19 })).toBe(
      "Fjern den eksisterende linje til coating i runde 19",
    );
  });

  it("finds the numbers in a decision with their provenance, and names field paths", () => {
    const figures = payloadFigures(file.rounds[0]!.decisions[0]!.payload);
    expect(figures).toEqual([
      { key: "price_eur", label: "Pris", unit: "EUR", figure: { value: 3_500_000, estimate: "catalog", confidence: "low" } },
    ]);
    expect(figureName("spec.capacity_t_per_h")).toEqual({ label: "Kapacitet (spec)", translated: true, unit: "t/h" });
    expect(figureName("pelleting price per line")).toEqual({ label: "pelleting price per line", translated: false });
  });
});

describe("fetching the decision log", () => {
  it("knows from the manifest whether the export wrote decisions.json", () => {
    expect(hasDecisionLog({ decision_log_rounds: [1, 2] })).toBe(true);
    expect(hasDecisionLog({ decision_log_rounds: [] })).toBe(false); // a scripted run
    expect(hasDecisionLog({})).toBe(true); // an older export: fetch to find out
  });

  it("does not fetch decisions.json for a run without one", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    try {
      await expect(fetchDecisions("no-log-run", false)).resolves.toBeNull();
      expect(fetchSpy).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("the steering committee's verdict", () => {
  it("says when the time limit ran out", () => {
    expect(steeringVerdict({ answer: "approve" })).toBe("godkendt");
    expect(steeringVerdict({ answer: "reject" })).toBe("afvist");
    expect(steeringVerdict({ answer: null })).toBe("ikke forelagt");
    expect(steeringVerdict({ answer: "reject", timed_out: true })).toBe("tidsgrænsen udløb");
  });
});

describe("retro numbers checked against the simulator", () => {
  it("marks a point whose numbers deviate", () => {
    const t = { original: "x", translated: null };
    const retro = {
      campaign: 2,
      round: 31,
      file: "log/retro_campaign_2.md",
      went_well: [t],
      do_differently: [],
      learned: [t, t],
      flags: { learned: [[], ["3,450 t (overview: 937 t)"]] },
    };
    expect(retroFlag(retro, "learned", 1)).toBe("Afviger fra simulatoren: 3,450 t (overblikket: 937 t)");
    expect(retroFlag(retro, "learned", 0)).toBeNull();
    expect(retroFlag(retro, "went_well", 0)).toBeNull();
  });
});
