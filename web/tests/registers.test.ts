import { describe, expect, it } from "vitest";

import { agentOf, canonicalRef, type DecisionLogFile, parseRef, proposalOf, type RoundLog } from "@/lib/decisions";
import {
  NO_ORDER_FILTER,
  NO_RESEARCH_FILTER,
  NO_STAFF_FILTER,
  normalizeUrl,
  orderMatches,
  type OrderRow,
  orderTotals,
  orderViews,
  priceCategoryLabel,
  type RegistersFile,
  reserveOf,
  researchViewMatches,
  researchViews,
  sortRows,
  staffMatches,
  staffTotals,
  staffViews,
  supplierGroups,
  supplierName,
  tabOf,
} from "@/lib/registers";

import { manifest } from "./fixtures";

const t = (original: string, translated: string | null = null) => ({ original, translated });
const choice = { price: null, steering: null, alternatives: [], key_assumption: null };

function round(r: number, parts: Partial<RoundLog>): RoundLog {
  return {
    format_version: 1,
    round: r,
    language: "da",
    mode: "full",
    mode_reason: "",
    cost_usd: 1,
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
    reserves: [],
    ...parts,
  };
}

const order = (id: string, parts: Partial<OrderRow> = {}): OrderRow => ({
  kind: "machine",
  id,
  what: `${id} line`,
  category: "process",
  supplier: "Cimbria Heid GmbH (Cimbria brand, Stockerau, Austria)",
  model: "Delta 117",
  spec_id: `SPEC-${id}`,
  stage: "pelleting",
  line_id: `L-${id}`,
  zone_id: "Z-PROD",
  ordered_round: 4,
  delivery_round: 14,
  delay_rounds: 0,
  install_round: 14,
  ready_round: 17,
  status: "on_order",
  price: { value: 3_500_000, estimate: "catalog", confidence: "low", interval: [2_000_000, 6_500_000] },
  confidence: "low",
  price_final: false,
  final_round: 14,
  overrun_eur: 0,
  overrun_round: null,
  overrun_share: null,
  final_price_eur: null,
  ...parts,
});

const reg: RegistersFile = {
  format_version: 1,
  run_id: "fixture",
  round: 10,
  capex_budget_eur: 30_000_000,
  orders: [
    order("M-PEL-1"),
    order("M-CLN-1", {
      ordered_round: 2,
      stage: "cleaning_calibration",
      status: "operational",
      price: { value: 400_000, source: "https://www.cimbria.com/delta/" },
      confidence: null,
      price_final: true,
      overrun_eur: 0,
      final_price_eur: 400_000,
    }),
    order("U-PWR-1", {
      kind: "utility",
      what: "Transformer",
      supplier: null,
      model: null,
      spec_id: null,
      stage: null,
      line_id: null,
      ordered_round: 6,
      price: { value: 140_000, estimate: "catalog", confidence: "low" },
      price_final: true,
      overrun_eur: 14_000,
      overrun_share: 0.1,
      final_price_eur: 154_000,
      status: "operational",
    }),
  ],
  staff: [
    {
      id: "S-PM",
      name: null,
      role: "project_manager",
      wage_class: "management",
      hourly_rate_dkk: 500,
      hours_per_month: null,
      specialty: null,
      hired_round: 1,
      left_round: null,
      employed: true,
      monthly_cost_eur: 10_746.2,
      cost_to_date_eur: 107_462,
      cost_center: "project",
      booked_as: "capex",
    },
    {
      id: "S-CONS-1",
      name: null,
      role: "consultant",
      wage_class: "consultant",
      hourly_rate_dkk: 2000,
      hours_per_month: 40,
      specialty: "ATEX",
      hired_round: 3,
      left_round: 8,
      employed: false,
      monthly_cost_eur: 10_723.86,
      cost_to_date_eur: 53_619.3,
      cost_center: "project",
      booked_as: "capex",
    },
  ],
  operators: { by_round: [{ round: 9, eur: 0 }, { round: 10, eur: 50_000 }], total_eur: 50_000, last_eur: 50_000 },
  catalog: {
    pages_dir: "data/research_catalog",
    prices_file: "data/research_catalog/prices.yaml",
    pages: [
      {
        id: "a",
        supplier: "Cimbria Heid GmbH (Cimbria brand)",
        url: "https://cimbria.com/a.pdf",
        title: "CC50",
        fetched: "2026-12-20",
        run_id: "fixture",
        round: 5,
        agent_id: "S-PE",
        pdf: true,
        notes: null,
        products: [{ model: "CC50", kind: "Coater", stages: ["coating"], figures: [] }],
      },
      {
        id: "b",
        supplier: "Cimbria Heid GmbH (Cimbria brand, Stockerau)",
        url: "https://cimbria.com/b.pdf",
        title: "GA 310",
        fetched: "2026-12-20",
        run_id: "other",
        round: 2,
        agent_id: "S-PE",
        pdf: true,
        notes: null,
        products: [{ model: "GA 310", kind: "Gravity table", stages: ["cleaning_calibration"], figures: [] }],
      },
      {
        id: "c",
        supplier: "Seed Processing Holland B.V.",
        url: "https://seedprocessing.nl/prm",
        title: "PRM-4200",
        fetched: "2026-12-20",
        run_id: "fixture",
        round: 3,
        agent_id: "S-PE",
        pdf: false,
        notes: null,
        products: [{ model: "PRM-4200", kind: "Pelleting pan", stages: ["pelleting"], figures: [] }],
      },
    ],
    price_categories: [],
    benchmarks: [],
    ubs_price_answers: [],
  },
};

const log: DecisionLogFile = {
  format_version: 1,
  run_id: "fixture",
  rounds: [
    round(2, {
      decisions: [
        {
          ...choice,
          seq: 1,
          action: "order_machine",
          payload: { action: "order_machine", machine_id: "M-CLN-1", spec_id: "SPEC-M-CLN-1", zone_id: "Z-PROD" },
          proposed_by: ["S-PE/P1 (orders M-CLN-1)"],
          detail: null,
          rationale: t("Clean first."),
          controller: null,
          price: { value: 400_000, source: "https://cimbria.com/delta" },
        },
      ],
      research: [
        {
          task_id: "R1",
          agent: "S-PE",
          stage: null,
          for_order: "M-CLN-1",
          equipment: true,
          status: "found",
          what: t("Delta datasheet"),
          why: t("Order"),
          result: t("Found"),
          queries: ["delta", "cimbria"],
          sources: [{ url: "http://cimbria.com/delta#specs", title: null }],
        },
      ],
    }),
    round(4, {
      decisions: [
        {
          ...choice,
          seq: 0,
          action: "order_machine",
          payload: { action: "order_machine", machine_id: "M-PEL-1", spec_id: "SPEC-M-PEL-1", zone_id: "Z-PROD" },
          proposed_by: ["S-PE/P3"],
          detail: null,
          rationale: t("Bottleneck."),
          controller: null,
        },
      ],
      research: [
        {
          task_id: "R1",
          agent: "S-OT",
          stage: "utilities",
          for_order: null,
          equipment: true,
          status: "partial",
          what: t("Delta again"),
          why: t("x"),
          result: t("y"),
          queries: [],
          sources: [{ url: "https://cimbria.com/delta", title: null }],
        },
      ],
      reserves: [{ kind: "machine", id: "M-PEL-1", price_eur: 3_500_000, confidence: "low", share: 0.3, reserve_eur: 1_050_000 }],
    }),
    round(6, {
      decisions: [
        {
          ...choice,
          seq: 2,
          action: "order_utility_unit",
          payload: { action: "order_utility_unit", unit: { id: "U-PWR-1", kind: "power" } },
          proposed_by: ["S-OT/P1"],
          detail: null,
          rationale: t("Power."),
          controller: null,
        },
        {
          ...choice,
          seq: 5,
          action: "hire",
          payload: { action: "hire", staff_id: "S-CONS-1", role: "consultant" },
          proposed_by: ["S-PM"],
          detail: null,
          rationale: t("ATEX review.", "ATEX-gennemgang."),
          controller: null,
        },
      ],
      rejections: [
        {
          ...choice,
          seq: 3,
          by: "project_manager",
          action: "order_utility_unit,order_utility_unit",
          payload: { proposal_ref: "S-OT/P1" },
          proposed_by: ["S-OT/P1 (U-HEAT-1 boiler)"],
          reason: t("Boiler later."),
          proposal: {
            ref: "S-OT/P1",
            title: "Power and heat",
            rationale: "",
            decisions: [
              { action: "order_utility_unit", unit: { id: "U-PWR-1", kind: "power" } },
              { action: "order_utility_unit", unit: { id: "U-HEAT-1", kind: "heat", description: "Boiler", price_eur: { value: 180_000, estimate: "c", confidence: "low" } } },
            ],
            est_cost_eur: 320_000,
          },
        },
        {
          ...choice,
          seq: 4,
          by: "controller",
          action: "order_machine",
          payload: { action: "order_machine", machine_id: "M-GRV-1", spec_id: "SPEC-M-PEL-1", zone_id: "Z-PROD" },
          proposed_by: ["S-PE/P2"],
          reason: t("No reserve."),
          proposal: null,
          price: { value: 300_000, estimate: "c", confidence: "medium" },
        },
      ],
      reserves: [{ kind: "machine", id: "M-PEL-1", price_eur: 3_500_000, confidence: "low", share: 0.3, reserve_eur: 1_050_000 }],
    }),
    round(8, { reserves: [] }),
  ],
};

describe("proposal refs", () => {
  it("reads a ref with a note after it as its agent and number", () => {
    expect(parseRef("S-OT/P2 (U-EXT-2)")).toEqual({ agent: "S-OT", proposal: "P2", ref: "S-OT/P2", note: "(U-EXT-2)" });
    expect(canonicalRef("S-PE/P1 (orders M-CLN-1/2, M-GRV-1/2)")).toBe("S-PE/P1");
    expect(canonicalRef(" s-ot / p2: extraction")).toBe("S-OT/P2");
    expect(canonicalRef("S-DATA-1/P1")).toBe("S-DATA-1/P1");
    expect(parseRef("S-PM")).toMatchObject({ agent: "S-PM", proposal: null, ref: "S-PM" });
    expect(agentOf("S-PE/P1 (x)")).toBe("S-PE");
    expect(proposalOf("S-PE/P1' (again)")).toBe("P1'");
  });
});

describe("the orders", () => {
  const views = orderViews(reg, log, manifest);
  const byKey = new Map(views.map((v) => [v.key, v]));

  it("joins each order with who proposed it, its card and its reserve", () => {
    const cleaner = byKey.get("M-CLN-1")!;
    expect(cleaner.proposed_by).toEqual(["S-PE/P1"]);
    expect(cleaner.decision).toEqual({ round: 2, key: "r02-d1" });
    expect(cleaner.confidence).toBe("source");
    expect(cleaner.reserve).toBeNull(); // a sourced price holds none
    expect(cleaner.reserve_known).toBe(true);
    const pel = byKey.get("M-PEL-1")!;
    expect(pel.reserve).toEqual({ eur: 1_050_000, share: 0.3, confidence: "low", released_round: 8 });
    expect(reserveOf("machine", "M-PEL-1", { ...log, rounds: log.rounds.slice(0, 3) })?.released_round).toBeNull();
  });

  it("lists rejected orders, but not the part of a proposal taken in the same round", () => {
    const rejected = views.filter((v) => v.rejected);
    expect(rejected.map((v) => v.id).sort()).toEqual(["M-GRV-1", "U-HEAT-1"]);
    const heat = rejected.find((v) => v.id === "U-HEAT-1")!;
    expect(heat).toMatchObject({
      kind: "utility",
      what: "Boiler",
      status: "rejected",
      rejected_round: 6,
      rejected_by: "project_manager",
      proposed_by: ["S-OT/P1"],
      decision: { round: 6, key: "r06-x3" },
    });
    expect(heat.price?.value).toBe(180_000);
    const grv = rejected.find((v) => v.id === "M-GRV-1")!;
    expect(grv.supplier).toBe(reg.orders[0]!.supplier); // its spec is known from M-PEL-1's order
    expect(grv.confidence).toBe("medium");
  });

  it("shows the rejected ones only on request, and sums the orders", () => {
    expect(views.filter((v) => orderMatches(v, NO_ORDER_FILTER))).toHaveLength(3);
    expect(views.filter((v) => orderMatches(v, { ...NO_ORDER_FILTER, rejected: true }))).toHaveLength(5);
    expect(views.filter((v) => orderMatches(v, { ...NO_ORDER_FILTER, q: "s-ot heat", rejected: true })).map((v) => v.id)).toEqual(["U-HEAT-1"]);
    expect(views.filter((v) => orderMatches(v, { ...NO_ORDER_FILTER, kind: "utility" })).map((v) => v.id)).toEqual(["U-PWR-1"]);
    const totals = orderTotals(views);
    expect(totals).toEqual({
      count: 3,
      estimated: 3_500_000 + 400_000 + 140_000,
      overrun: 14_000,
      capex: 4_054_000,
      reserveHeld: 0, // M-PEL-1's was released in round 8
    });
  });
});

describe("the research", () => {
  const views = researchViews(log, reg, manifest);

  it("finds the decisions that cite a task's sources, in its round or later", () => {
    const first = views.find((v) => v.key === "r02-R1")!;
    expect(first.used).toEqual([{ round: 2, key: "r02-d1", label: expect.stringContaining("M-CLN-1") }]);
    expect(first.stage).toBe("cleaning_calibration"); // from the order it was for
    const later = views.find((v) => v.key === "r04-R1")!;
    expect(later.used).toEqual([]); // the citing decision came before it
    expect(later.stage).toBe("utilities");
    expect(normalizeUrl("http://www.Cimbria.com/delta/#x")).toBe(normalizeUrl("https://cimbria.com/delta"));
  });

  it("filters by use, status and words", () => {
    expect(views.filter((v) => researchViewMatches(v, { ...NO_RESEARCH_FILTER, used: "yes" })).map((v) => v.key)).toEqual(["r02-R1"]);
    expect(views.filter((v) => researchViewMatches(v, { ...NO_RESEARCH_FILTER, used: "no", status: "partial" }))).toHaveLength(1);
    expect(views.filter((v) => researchViewMatches(v, { ...NO_RESEARCH_FILTER, q: "cimbria delta" }))).toHaveLength(2);
    expect(views.filter((v) => researchViewMatches(v, { ...NO_RESEARCH_FILTER, q: "delta datasheet" }))).toHaveLength(1);
  });

  it("groups the catalog's pages by supplier", () => {
    expect(supplierName("Cimbria Heid GmbH (Cimbria brand)")).toBe("Cimbria Heid GmbH");
    const groups = supplierGroups(reg.catalog.pages, "", "");
    expect(groups.map((g) => [g.supplier, g.pages.length])).toEqual([
      ["Cimbria Heid GmbH", 2],
      ["Seed Processing Holland B.V.", 1],
    ]);
    expect(supplierGroups(reg.catalog.pages, "", "pelleting").map((g) => g.supplier)).toEqual(["Seed Processing Holland B.V."]);
    expect(supplierGroups(reg.catalog.pages, "ga 310", "").flatMap((g) => g.pages.map((p) => p.id))).toEqual(["b"]);
  });

  it("names the price categories in Danish", () => {
    expect(priceCategoryLabel({ id: "cleaning_calibration", name: "Cleaning and calibration" })).toBe("Rensning og kalibrering");
    expect(priceCategoryLabel({ id: "building", name: "Hall per m2" })).toBe("Hal pr. m²");
    expect(priceCategoryLabel({ id: "new_thing", name: "New thing" })).toBe("New thing");
  });
});

describe("the staff", () => {
  const views = staffViews(reg, log);

  it("gives each person the reason for the hire, and the crews one row", () => {
    expect(views.map((v) => v.key)).toEqual(["S-PM", "S-CONS-1", "operators"]);
    expect(views[0]).toMatchObject({ why: "start", rationale: null, decision: null });
    expect(views[1]).toMatchObject({ why: "decision", decision: { round: 6, key: "r06-d5" }, hours_per_month: 40, left_round: 8 });
    expect(views[1]!.rationale?.translated).toBe("ATEX-gennemgang.");
    expect(views[2]).toMatchObject({ operators: true, booked_as: "opex", hired_round: 10, monthly_eur: 50_000 });
  });

  it("sums what is paid now and to date, by capex and opex", () => {
    expect(staffTotals(views)).toEqual({
      people: 1,
      monthly: 10_746.2 + 50_000,
      toDate: 107_462 + 53_619.3 + 50_000,
      capex: 107_462 + 53_619.3,
      opex: 50_000,
    });
    expect(views.filter((v) => staffMatches(v, { ...NO_STAFF_FILTER, now: true })).map((v) => v.key)).toEqual(["S-PM", "operators"]);
    expect(views.filter((v) => staffMatches(v, { ...NO_STAFF_FILTER, booked: "opex" })).map((v) => v.key)).toEqual(["operators"]);
    expect(views.filter((v) => staffMatches(v, { ...NO_STAFF_FILTER, q: "atex" })).map((v) => v.key)).toEqual(["S-CONS-1"]);
  });
});

describe("tables", () => {
  it("sorts with empty values last in both directions, and keeps ties in order", () => {
    const rows = [
      { id: "a", v: 3 },
      { id: "b", v: null },
      { id: "c", v: 1 },
      { id: "d", v: 3 },
    ];
    expect(sortRows(rows, (r) => r.v, "asc").map((r) => r.id)).toEqual(["c", "a", "d", "b"]);
    expect(sortRows(rows, (r) => r.v, "desc").map((r) => r.id)).toEqual(["a", "d", "c", "b"]);
    const names = [{ n: "M-PEL-10" }, { n: "M-PEL-2" }, { n: "Ø" }, { n: "a" }];
    expect(sortRows(names, (r) => r.n, "asc").map((r) => r.n)).toEqual(["a", "M-PEL-2", "M-PEL-10", "Ø"]);
  });

  it("reads the tab from the address", () => {
    expect(tabOf("orders")).toBe("orders");
    expect(tabOf(undefined)).toBe("feed");
    expect(tabOf("nope")).toBe("feed");
  });
});
