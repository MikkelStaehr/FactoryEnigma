import { describe, expect, it } from "vitest";

import { groupRuns, isTestRun, runKind } from "@/lib/runs";
import type { RunIndexEntry } from "@/lib/types";

const run = (run_id: string, kind?: RunIndexEntry["kind"], exported_at = "2026-12-21T00:00:00+00:00"): RunIndexEntry => ({
  run_id,
  scenario: "greenfield_start",
  kind,
  rounds: [1, 2],
  exported_at,
});

describe("runs on the home page", () => {
  it("takes the export's kind, else guesses from the id", () => {
    expect(runKind(run("m19", "mock"))).toBe("mock");
    expect(runKind(run("20261221-1402-greenfield_start-s1-ca78"))).toBe("agents");
    expect(runKind(run("demo-sim-statuses"))).toBeNull();
    expect(isTestRun(run("demo-sim-statuses"))).toBe(true);
    // A mock run with an agents' id is a test run once the export says so.
    expect(isTestRun(run("20261219-1132-greenfield_start-s1-e3f7", "mock"))).toBe(true);
  });

  it("lists the real runs newest first, the test runs apart", () => {
    const { real, tests } = groupRuns([
      run("20261219-2121-greenfield_start-s1-2390", "agents"),
      run("plan-run1-continued", "scripted"),
      run("20261222-0858-greenfield_start-s1-add9", "agents"),
      run("m19", "mock", "2026-12-22T00:00:00+00:00"),
    ]);
    expect(real.map((r) => r.run_id)).toEqual([
      "20261222-0858-greenfield_start-s1-add9",
      "20261219-2121-greenfield_start-s1-2390",
    ]);
    expect(tests.map((r) => r.run_id)).toEqual(["m19", "plan-run1-continued"]);
  });
});
