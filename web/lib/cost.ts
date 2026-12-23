/** The cost per unit the panel shows: the campaign year's figure so far as the main
 * number, the month's beside it. A month's figure swings: sales fall in a few months
 * while the costs run every month. */

import { num } from "./labels";
import type { RoundFile } from "./types";

export interface CostTile {
  /** The main number (EUR per unit), or null when there is none. */
  value: number | null;
  /** What the main number is. */
  basis: "year" | "month";
  lines: string[];
}

export const COST_EXPLANATION =
  "Hovedtallet er kampagneåret hidtil: alle omkostninger og afskrivninger fra august til " +
  "denne måned, delt med de units, der er solgt i perioden (samme tal som kampagnens " +
  "resultat, når året er gået). Månedens tal svinger meget, fordi salget falder i få " +
  "måneder, mens omkostningerne løber hver måned.";

export function costTile(data: RoundFile): CostTile {
  const econ = data.report.economics;
  const month = `måned ${econ.cost_per_unit_eur === null ? "–" : num(econ.cost_per_unit_eur, 2)}`;
  const year = data.derived.campaign_year;
  if (year === undefined) {
    // An export from before the campaign year was exported: the month alone.
    return { value: econ.cost_per_unit_eur, basis: "month", lines: [`måned · ${num(econ.units_sold)} solgt`] };
  }
  if (year === null) return { value: null, basis: "year", lines: ["før første kampagneår", month] };
  return { value: year.cost_per_unit_eur, basis: "year", lines: [`kampagneår ${year.campaign} hidtil`, month] };
}

/** The tile's tooltip: the explanation, the rounds it covers and the units sold. */
export function costDetail(data: RoundFile): string {
  const year = data.derived.campaign_year;
  const sold = `Solgt i måneden: ${num(data.report.economics.units_sold)} units.`;
  if (!year) return `${COST_EXPLANATION} ${sold}`;
  const span = year.from_round === year.to_round ? `runde ${year.from_round}` : `runde ${year.from_round}–${year.to_round}`;
  return `${COST_EXPLANATION} Kampagneår ${year.campaign} hidtil: ${span}, ${num(year.units_sold)} units solgt. ${sold}`;
}
