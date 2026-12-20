/** The timeline: rounds 1-38 with campaigns, build windows and the legacy deadline. */

import { MONTH_LETTERS } from "./labels";
import type { Manifest } from "./types";

export interface TimelineCell {
  round: number;
  year: number;
  month: number;
  letter: string;
  campaign: number | null;
  build: boolean; // in a build window
  deadline: boolean; // the legacy removal deadline
  hasData: boolean;
}

export interface Band {
  kind: "campaign" | "build";
  first: number;
  last: number;
  label: string;
}

export function timelineCells(manifest: Manifest): TimelineCell[] {
  const exported = new Set(manifest.rounds);
  return manifest.calendar.map((c) => ({
    round: c.round,
    year: c.year,
    month: c.month,
    letter: MONTH_LETTERS[c.month - 1] ?? "",
    campaign: c.campaign,
    build: manifest.build_windows.some((w) => w.first_round <= c.round && c.round <= w.last_round),
    deadline: c.round === manifest.legacy_removal_deadline_round,
    hasData: exported.has(c.round),
  }));
}

export function timelineBands(manifest: Manifest): Band[] {
  const bands: Band[] = [
    ...manifest.campaigns.map((c) => ({
      kind: "campaign" as const,
      first: c.first_round,
      last: c.last_round,
      label: `Kampagne ${c.campaign}`,
    })),
    ...manifest.build_windows.map((w) => ({
      kind: "build" as const,
      first: w.first_round,
      last: w.last_round,
      label: "Byggevindue",
    })),
  ];
  return bands.sort((a, b) => a.first - b.first);
}

/** The nearest exported round to ``round`` in a direction (for stepping). */
export function stepRound(manifest: Manifest, round: number, direction: 1 | -1): number {
  const rounds = [...manifest.rounds].sort((a, b) => a - b);
  if (direction > 0) return rounds.find((r) => r > round) ?? round;
  return [...rounds].reverse().find((r) => r < round) ?? round;
}
