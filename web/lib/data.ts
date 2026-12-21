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

/** Load ``first`` now, then the other rounds in the background, a few at a time. */
export async function loadRounds(
  runId: string,
  rounds: number[],
  first: number,
  onRound: (data: RoundFile) => void,
): Promise<void> {
  onRound(await fetchRound(runId, first));
  const rest = rounds.filter((r) => r !== first).sort((a, b) => Math.abs(a - first) - Math.abs(b - first));
  const workers = Array.from({ length: 3 }, async () => {
    for (let r = rest.shift(); r !== undefined; r = rest.shift()) {
      onRound(await fetchRound(runId, r));
    }
  });
  await Promise.all(workers);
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
