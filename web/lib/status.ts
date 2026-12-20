/** What each element looks like in a round, from the export's derived status. */

import type { VisualStatus } from "./labels";
import type { PlacedElement, RoundFile } from "./types";

export function visualStatus(e: PlacedElement, round: RoundFile | undefined): VisualStatus {
  if (!round) return "absent";
  const d = round.derived;
  switch (e.kind) {
    case "machine": {
      const m = d.machines.find((x) => x.id === e.id);
      if (!m) return "absent";
      return m.down ? "down" : m.status;
    }
    case "legacy": {
      const l = d.legacy.find((x) => x.id === e.id);
      if (!l || l.status === "removed") return "absent";
      return l.status === "removing" ? "removing" : "legacy";
    }
    case "buffer": {
      const b = d.buffers.find((x) => x.id === e.id);
      if (!b) return "absent";
      return b.status === "ready" ? "operational" : b.status;
    }
    case "utility": {
      const u = d.utility_units.find((x) => x.id === e.id);
      if (!u) return "absent";
      return u.status;
    }
  }
}

/** How a status is drawn on top of the element's tone (its line, legacy or neutral).
 * Running equipment is solid and lit; ordered equipment is a faint ghost with thin,
 * dark edges, so the eye finds what runs first. Orange is kept for the bottleneck and
 * the selected element. */
export interface Look {
  body: number; // opacity of the machine itself
  bright: number; // tone multiplier (dimmed when waiting, dark when down)
  edges: number; // opacity of the thin outline (ghosts)
  crate: number; // packed crate (delivered, waiting to be installed)
  scaffold: number; // installation frame
  lamp: "none" | "off" | "fault";
  motion: boolean; // moving parts turn
  sink: number; // metres below the floor (removed legacy sinks as it fades)
}

const L = (look: Partial<Look>): Look => ({
  body: 0,
  bright: 1,
  edges: 0,
  crate: 0,
  scaffold: 0,
  lamp: "none",
  motion: false,
  sink: 0,
  ...look,
});

export const LOOK: Record<VisualStatus, Look> = {
  absent: L({}),
  planned: L({ edges: 0.05 }),
  on_order: L({ body: 0.035, edges: 0.16 }),
  in_storage: L({ crate: 1 }),
  commissioning: L({ body: 0.45, scaffold: 1 }),
  waiting_for_utilities: L({ body: 1, bright: 0.55, lamp: "off" }),
  operational: L({ body: 1, motion: true }),
  down: L({ body: 1, bright: 0.38, lamp: "fault" }),
  legacy: L({ body: 1, motion: true }),
  removing: L({ body: 0.22, edges: 0.1, sink: 0.6 }),
};
