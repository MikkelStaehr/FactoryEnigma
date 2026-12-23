import { describe, expect, it } from "vitest";

import { costDetail, costTile } from "@/lib/cost";

import { round10 } from "./fixtures";

describe("costTile", () => {
  it("shows the campaign year so far as the main number and the month beside it", () => {
    const data = round10();
    data.report.economics = { ...data.report.economics, cost_per_unit_eur: 41.95, units_sold: 59070 };
    data.derived.campaign_year = { campaign: 1, from_round: 8, to_round: 10, cost_per_unit_eur: 23.4, units_sold: 80000 };
    expect(costTile(data)).toEqual({
      value: 23.4,
      basis: "year",
      lines: ["kampagneår 1 hidtil", "måned 41,95"],
    });
    expect(costDetail(data)).toContain("Kampagneår 1 hidtil: runde 8–10, 80.000 units solgt. Solgt i måneden: 59.070 units.");
  });

  it("has no main number before the first campaign year, and the month in older exports", () => {
    const data = round10();
    data.derived.campaign_year = null;
    expect(costTile(data).value).toBeNull();
    expect(costTile(data).lines[0]).toBe("før første kampagneår");
    delete data.derived.campaign_year;
    expect(costTile(data)).toMatchObject({ value: 1.1, basis: "month" });
  });
});
