/** Danish labels and number formats for the GUI. */

import type { FlowStage } from "./types";

export const MONTHS = [
  "januar",
  "februar",
  "marts",
  "april",
  "maj",
  "juni",
  "juli",
  "august",
  "september",
  "oktober",
  "november",
  "december",
];

export const MONTH_LETTERS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

export const STAGE_LABEL: Record<FlowStage, string> = {
  raw_receipt: "Råvaremodtagelse",
  pre_cleaning: "Forrensning",
  cleaning_calibration: "Rensning og kalibrering",
  grinding: "Slibning",
  optical_sorting: "Optisk sortering",
  steeping: "Steeping",
  priming: "Priming",
  pelleting: "Pillering",
  storage: "Lager",
  coating: "Coating",
  packing: "Pakning",
  palletizing: "Palletering",
  shipping: "Forsendelse",
};

/** What an element shows as in the GUI: the simulator's status, or "down". */
export type VisualStatus =
  | "absent"
  | "planned"
  | "on_order"
  | "in_storage"
  | "commissioning"
  | "waiting_for_utilities"
  | "operational"
  | "down"
  | "legacy"
  | "removing";

export const STATUS_LABEL: Record<VisualStatus, string> = {
  absent: "ikke i anlægget",
  planned: "planlagt",
  on_order: "bestilt",
  in_storage: "på lager",
  commissioning: "installeres",
  waiting_for_utilities: "venter på forsyning",
  operational: "i drift",
  down: "nede",
  legacy: "eksisterende linje i drift",
  removing: "fjernes i denne runde",
};

/** Zone names in the GUI follow the zone's kind, whatever the name in the data. */
export const ZONE_KIND_LABEL: Record<string, string> = {
  raw_receipt: "Råvaremodtagelse",
  production: "Produktionshal",
  warehouse: "Lager",
  analysis_lab: "Laboratorium",
  utilities: "Forsyning",
  office: "Kontor",
  shipping: "Forsendelse",
  other: "Øvrigt",
};

/** A zone's Danish name; zones of the same kind are numbered (Lager 1, Lager 2). */
export function zoneName(
  zone: { id: string; zone_kind: string },
  zones: { id: string; zone_kind: string }[],
): string {
  const base = ZONE_KIND_LABEL[zone.zone_kind] ?? "Zone";
  const same = zones.filter((z) => z.zone_kind === zone.zone_kind).map((z) => z.id).sort();
  return same.length > 1 ? `${base} ${same.indexOf(zone.id) + 1}` : base;
}

export const UTILITY_LABEL: Record<string, string> = {
  power: "El",
  heat: "Varme",
  compressed_air: "Trykluft",
  extraction: "Udsugning",
};

export const UTILITY_UNIT: Record<string, string> = {
  power: "kW",
  heat: "kW",
  compressed_air: "Nm³/h",
  extraction: "m³/h",
};

export const CATEGORY_LABEL: Record<string, string> = {
  process: "Procesmaskine",
  conveying: "Transport",
  sampling: "Prøvetagning",
  inline_sensor: "Inline-sensor",
  lab_instrument: "Laboratorieinstrument",
  other: "Andet udstyr",
};

const nf = (digits: number) =>
  new Intl.NumberFormat("da-DK", { maximumFractionDigits: digits, minimumFractionDigits: 0 });

export function num(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return nf(digits).format(value);
}

/** EUR in a short form: 28,7 mio., 450.000. */
export function eur(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${nf(abs >= 10_000_000 ? 1 : 2).format(value / 1_000_000)} mio.`;
  return nf(0).format(value);
}

export function roundTitle(round: number, year: number, month: number): string {
  return `${MONTHS[month - 1] ?? ""} år ${year}`.trim() + ` · runde ${round}`;
}
