/** Reading the exported files (web/public/runs, written by `ubs-sim export-web`). */

import type { DecisionLogFile } from "./decisions";
import type { RegistersFile } from "./registers";
import type { Manifest, RoundFile } from "./types";

const cache = new Map<string, Promise<RoundFile>>();

export function roundUrl(runId: string, round: number): string {
  return `/runs/${encodeURIComponent(runId)}/round_${String(round).padStart(2, "0")}.json`;
}

export function fetchRound(runId: string, round: number): Promise<RoundFile> {
  const url = roundUrl(runId, round);
  let pending = cache.get(url);
  if (!pending) {
    pending = fetch(url).then((res) => {
      if (!res.ok) throw new Error(`${url}: ${res.status}`);
      return res.json() as Promise<RoundFile>;
    });
    pending.catch(() => cache.delete(url));
    cache.set(url, pending);
  }
  return pending;
}

/** Wait until the browser is idle (or a moment has passed), so background loading
 * never competes with the first frames or with the user. */
function idle(): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window !== "undefined" && "requestIdleCallback" in window) {
      window.requestIdleCallback(() => resolve(), { timeout: 500 });
    } else {
      setTimeout(resolve, 30);
    }
  });
}

/** Load ``first`` now, then its neighbours (the arrow keys go there next), then the
 * other rounds one at a time when the browser is idle, nearest first. */
export async function loadRounds(
  runId: string,
  rounds: number[],
  first: number,
  onRound: (data: RoundFile) => void,
): Promise<void> {
  onRound(await fetchRound(runId, first));
  const near = rounds.filter((r) => r !== first && Math.abs(r - first) <= 2);
  await Promise.all(near.map(async (r) => onRound(await fetchRound(runId, r))));
  const rest = rounds
    .filter((r) => Math.abs(r - first) > 2)
    .sort((a, b) => Math.abs(a - first) - Math.abs(b - first));
  for (const r of rest) {
    await idle();
    onRound(await fetchRound(runId, r));
  }
}

// ------------------------------------------------------------------ the decision log

const logs = new Map<string, Promise<DecisionLogFile | null>>();

/** Whether the export wrote decisions.json. An export from before the manifest listed
 * the decision log's rounds may have one: it is fetched to find out. */
export function hasDecisionLog(manifest: Pick<Manifest, "decision_log_rounds">): boolean {
  return manifest.decision_log_rounds === undefined || manifest.decision_log_rounds.length > 0;
}

/** decisions.json; null when the run was exported without a decision log (then nothing
 * is fetched, so a scripted run's pages log no 404). */
export function fetchDecisions(runId: string, expected = true): Promise<DecisionLogFile | null> {
  let pending = logs.get(runId);
  if (!pending && !expected) {
    pending = Promise.resolve(null);
    logs.set(runId, pending);
  }
  if (!pending) {
    const url = `/runs/${encodeURIComponent(runId)}/decisions.json`;
    pending = fetch(url).then((res) => {
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`${url}: ${res.status}`);
      return res.json() as Promise<DecisionLogFile>;
    });
    pending.catch(() => logs.delete(runId));
    logs.set(runId, pending);
  }
  return pending;
}

// ------------------------------------------------------------------ the registers

const registers = new Map<string, Promise<RegistersFile | null>>();

/** registers.json; null when the run was exported before export-web wrote it. */
export function fetchRegisters(runId: string): Promise<RegistersFile | null> {
  let pending = registers.get(runId);
  if (!pending) {
    const url = `/runs/${encodeURIComponent(runId)}/registers.json`;
    pending = fetch(url).then((res) => {
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`${url}: ${res.status}`);
      return res.json() as Promise<RegistersFile>;
    });
    pending.catch(() => registers.delete(runId));
    registers.set(runId, pending);
  }
  return pending;
}
