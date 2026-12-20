import { STAGE_LABEL } from "@/lib/labels";
import type { PlacedElement, RoundFile } from "@/lib/types";

function short(text: string, max = 64): string {
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

/** A short name for an element: the machine's model, the unit's description, ... */
export function elementTitle(e: PlacedElement, data: RoundFile | undefined): string {
  switch (e.kind) {
    case "legacy":
      return `Eksisterende linje · ${STAGE_LABEL[e.stage]}`;
    case "machine": {
      const spec = data?.state.machine_catalog.find((s) => s.id === e.spec_id);
      return spec ? short(spec.model) : e.id;
    }
    case "utility": {
      const unit = data?.state.utilities.units.find((u) => u.id === e.id);
      return unit ? short(unit.description) : e.id;
    }
    case "buffer": {
      const buf = data?.state.buffers.find((b) => b.id === e.id);
      return buf?.name ?? e.id;
    }
  }
}
