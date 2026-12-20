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

/** How a status is drawn. Neutral tones only; the orange accent is kept for the
 * bottleneck and the selected element. */
export interface Look {
  body: number; // opacity of the machine itself
  tone: string; // body colour
  edges: number; // opacity of the outline (ghost)
  crate: number; // packed crate (delivered, waiting to be installed)
  scaffold: number; // installation frame
  lamp: "none" | "off" | "fault";
  motion: boolean; // moving parts turn
  sink: number; // metres below the floor (removed legacy sinks as it fades)
}

const T = {
  body: "#d8d2c6",
  legacy: "#7d776c",
  dim: "#5a5650",
  down: "#3e3b37",
};

export const LOOK: Record<VisualStatus, Look> = {
  absent: { body: 0, tone: T.body, edges: 0, crate: 0, scaffold: 0, lamp: "none", motion: false, sink: 0 },
  planned: { body: 0, tone: T.body, edges: 0.12, crate: 0, scaffold: 0, lamp: "none", motion: false, sink: 0 },
  on_order: { body: 0.1, tone: T.body, edges: 0.45, crate: 0, scaffold: 0, lamp: "none", motion: false, sink: 0 },
  in_storage: { body: 0, tone: T.body, edges: 0, crate: 1, scaffold: 0, lamp: "none", motion: false, sink: 0 },
  commissioning: { body: 0.55, tone: T.body, edges: 0.25, crate: 0, scaffold: 1, lamp: "none", motion: false, sink: 0 },
  waiting_for_utilities: { body: 1, tone: T.dim, edges: 0, crate: 0, scaffold: 0, lamp: "off", motion: false, sink: 0 },
  operational: { body: 1, tone: T.body, edges: 0, crate: 0, scaffold: 0, lamp: "none", motion: true, sink: 0 },
  down: { body: 1, tone: T.down, edges: 0, crate: 0, scaffold: 0, lamp: "fault", motion: false, sink: 0 },
  legacy: { body: 1, tone: T.legacy, edges: 0, crate: 0, scaffold: 0, lamp: "none", motion: true, sink: 0 },
  removing: { body: 0.3, tone: T.legacy, edges: 0.3, crate: 0, scaffold: 0, lamp: "none", motion: false, sink: 0.6 },
};
