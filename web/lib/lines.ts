/**
 * Colour by line: machines and the seed flow take their line's tone (line 1 / line 2).
 * Legacy lines keep their patina, shared equipment (utilities, buffers, lab, equipment
 * off the lines) stays neutral. Orange is kept for the bottleneck and the selection.
 */

import type { PlacedElement, RoundFile } from "./types";

export type Tone = "line1" | "line2" | "legacy" | "neutral";

export const TONE_COLOR: Record<Tone, string> = {
  line1: "#c8b48f", // warm sand
  line2: "#8d9aa5", // cool slate
  legacy: "#8a8376", // patina
  neutral: "#cdc7bc",
};

export const TONE_LABEL: Record<Tone, string> = {
  line1: "Linje 1",
  line2: "Linje 2",
  legacy: "Eksisterende",
  neutral: "Fælles",
};

/** Each line's number (1 or 2): its place in its process step's list of lines. */
export function lineNumbers(data: RoundFile | undefined): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const step of data?.state.process_steps ?? []) {
    step.lines.forEach((line, i) => numbers.set(line.id, i + 1));
  }
  return numbers;
}

export function lineTone(lineNo: number | undefined): Tone {
  if (lineNo === 1) return "line1";
  if (lineNo === 2) return "line2";
  return "neutral";
}

export function elementTone(e: PlacedElement, lines: Map<string, number>): Tone {
  if (e.kind === "legacy") return "legacy";
  if (e.kind === "machine" && e.line_id) return lineTone(lines.get(e.line_id));
  return "neutral";
}
