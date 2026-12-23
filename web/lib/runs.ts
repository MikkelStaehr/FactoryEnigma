/** The exported runs on the home page: the agent team's real runs, and test runs (the
 * mock LLM, scripted plans, the simulator alone) apart from them. */

import type { RunIndexEntry, RunKind } from "./types";

export const KIND_LABEL: Record<RunKind, string> = {
  agents: "agentteam",
  mock: "mock-LLM",
  scripted: "scriptet plan",
  sim: "kun simulator",
};

/** The id the agents give a run: <date>-<time>-<scenario>-s<seed>-<hex>. Any other id was
 * given by hand (`--run-id`: demos, mocks and plans). */
const AGENT_RUN_ID = /^\d{8}-\d{4}-.+-s\d+-[0-9a-f]{4}$/;

/** The run's kind: the export's, else (exports from before 23 December 2026) agents
 * when the id is one the agents gave, otherwise unknown (shown as a test run). */
export function runKind(run: Pick<RunIndexEntry, "run_id" | "kind">): RunKind | null {
  if (run.kind) return run.kind;
  return AGENT_RUN_ID.test(run.run_id) ? "agents" : null;
}

export function isTestRun(run: Pick<RunIndexEntry, "run_id" | "kind">): boolean {
  return runKind(run) !== "agents";
}

/** The runs split into the real ones and the test runs, each newest first. */
export function groupRuns(runs: RunIndexEntry[]): { real: RunIndexEntry[]; tests: RunIndexEntry[] } {
  const newest = (a: RunIndexEntry, b: RunIndexEntry) => b.exported_at.localeCompare(a.exported_at);
  return {
    real: runs.filter((r) => !isTestRun(r)).sort((a, b) => b.run_id.localeCompare(a.run_id)),
    tests: runs.filter(isTestRun).sort(newest),
  };
}
