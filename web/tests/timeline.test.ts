import { describe, expect, it } from "vitest";

import { parseMonthLog, section } from "@/lib/monthlog";
import { stepRound, timelineBands, timelineCells } from "@/lib/timeline";

import { manifest, round10 } from "./fixtures";

describe("timeline", () => {
  it("has 38 rounds with campaigns, build windows and the legacy deadline", () => {
    const cells = timelineCells(manifest);
    expect(cells).toHaveLength(38);
    expect(cells.filter((c) => c.campaign === 1).map((c) => c.round)).toEqual([8, 9, 10, 11, 12, 13, 14]);
    expect(cells.filter((c) => c.build).map((c) => c.round)).toEqual([
      1, 2, 3, 4, 5, 6, 7, 15, 16, 17, 18, 19, 27, 28, 29, 30, 31,
    ]);
    expect(cells.find((c) => c.deadline)?.round).toBe(19);
    expect(cells.filter((c) => c.hasData)).toHaveLength(10);
    expect(cells[7]!.letter).toBe("A");
  });

  it("lists the bands in time order", () => {
    expect(timelineBands(manifest).map((b) => `${b.label} ${b.first}-${b.last}`)).toEqual([
      "Byggevindue 1-7",
      "Kampagne 1 8-14",
      "Byggevindue 15-19",
      "Kampagne 2 20-26",
      "Byggevindue 27-31",
      "Kampagne 3 32-38",
    ]);
  });

  it("steps only between exported rounds", () => {
    expect(stepRound(manifest, 4, 1)).toBe(5);
    expect(stepRound(manifest, 10, 1)).toBe(10);
    expect(stepRound(manifest, 1, -1)).toBe(1);
  });
});

describe("parseMonthLog", () => {
  it("splits the log into its sections", () => {
    const log = parseMonthLog(round10().log_md!);
    expect(log.title).toBe("Månedslog: runde 10");
    expect(log.intro).toBe("intro");
    expect(log.sections.map((s) => s.slug)).toEqual(["kort-fortalt", "beslutninger"]);
    expect(section(log, "Kort fortalt")?.body).toBe("Tekst.");
  });
});
