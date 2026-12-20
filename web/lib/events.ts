/**
 * The simulator's events in Danish. The simulator writes each event's detail in English
 * (sim/src/ubs_sim/engine: runner.py and flow.py); the GUI translates it by the event's
 * kind, reading the numbers out of the English sentence. A detail whose sentence the GUI
 * does not recognise keeps its English text, and an unknown kind is shown as it is.
 */

import { STAGE_LABEL, UTILITY_LABEL } from "./labels";
import type { FlowStage } from "./types";

export interface SimEventLike {
  kind: string;
  subject: string;
  detail: string;
}

export interface EventText {
  /** The kind in Danish, or the kind itself when unknown. */
  label: string;
  subject: string;
  detail: string;
  /** False when the detail kept the simulator's English text. */
  translated: boolean;
}

export const EVENT_LABEL: Record<string, string> = {
  breakdown: "Nedbrud",
  delivery_delay: "Leveringsforsinkelse",
  install_moved: "Installation flyttet",
  price_overrun: "Prisoverskridelse",
  sickness: "Sygdom",
  no_buffer: "Ingen buffer",
  waiting_for_utilities: "Venter på forsyning",
  raw_write_off: "Råvare afskrevet",
  forced_legacy_removal: "Tvungen fjernelse",
  end_of_game_write_off: "Afskrevet ved spillets slut",
  below_germination: "Under spireminimum",
  raw_unprocessed: "Råvare ikke forarbejdet",
};

/** An English number ("1,234.5") in Danish ("1.234,5"), with the same decimals. */
function n(text: string): string {
  const value = Number(text.replace(/,/g, ""));
  if (!Number.isFinite(value)) return text;
  const decimals = text.includes(".") ? (text.split(".")[1]?.length ?? 0) : 0;
  return new Intl.NumberFormat("da-DK", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

function stage(value: string): string {
  return STAGE_LABEL[value as FlowStage]?.toLowerCase() ?? value;
}

/** "1 parti", "3 partier". */
function lots(count: string): string {
  return `${count} ${count === "1" ? "parti" : "partier"}`;
}

function list(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} og ${items[items.length - 1]}`;
}

/** A line in the flow: a new line's id, or a legacy line by its step. */
function lineName(key: string): string {
  if (key.startsWith("legacy:")) return `Den eksisterende linje til ${stage(key.slice(7))}`;
  return `Linje ${key}`;
}

/** The asset in a price overrun: "machine M-1 (model)", "buffer B-1", ... */
function assetName(label: string): string {
  const kinds: [string, string][] = [
    ["machine ", "Maskine "],
    ["buffer ", "Buffer "],
    ["building ", "Bygning "],
    ["utility unit ", "Forsyningsenhed "],
  ];
  for (const [en, da] of kinds) if (label.startsWith(en)) return da + label.slice(en.length);
  return label;
}

const CONFIDENCE: Record<string, string> = { low: "lav", medium: "middel", high: "høj" };

const NUM = "([\\d,]+(?:\\.\\d+)?)";

/** Each kind's sentence (as the simulator writes it) and its Danish version. */
const DETAIL: Record<string, (detail: string) => string | null> = {
  breakdown: (d) => {
    const m = d.match(new RegExp(`^(.+) stopped for ${NUM} h$`));
    return m ? `${lineName(m[1]!)} stod stille i ${n(m[2]!)} timer` : null;
  },
  delivery_delay: (d) => {
    const m = d.match(/^delivery moved from round (\d+) to round (\d+)$/);
    return m ? `Leveringen er flyttet fra runde ${m[1]} til runde ${m[2]}` : null;
  },
  install_moved: (d) => {
    const m = d.match(/^installation moved to round (\d+) \(delivery\)$/);
    return m ? `Installationen er flyttet til runde ${m[1]}, fordi leveringen er forsinket` : null;
  },
  price_overrun: (d) => {
    const m = d.match(
      new RegExp(
        `^(.+): final price EUR ${NUM}, (\\d+)% over the estimate of EUR ${NUM} \\((\\w+) confidence\\)` +
          `(?:; EUR ${NUM} not booked: the budget is used up)?$`,
      ),
    );
    if (!m) return null;
    const sure = CONFIDENCE[m[5]!] ?? m[5];
    let out =
      `${assetName(m[1]!)}: endelig pris ${n(m[2]!)} EUR, ${m[3]} % over overslaget ` +
      `på ${n(m[4]!)} EUR (${sure} sikkerhed)`;
    if (m[6]) out += `; ${n(m[6])} EUR er ikke bogført, fordi budgettet er brugt op`;
    return out;
  },
  sickness: (d) => {
    const m = d.match(/^(\d+) line-day\(s\) without enough operators$/);
    if (!m) return null;
    return `${m[1]} ${m[1] === "1" ? "linjedag" : "linjedage"} uden nok operatører`;
  },
  no_buffer: (d) => {
    const m = d.match(/^no buffer after (\w+) for the germination hold; the step is blocked$/);
    return m
      ? `Ingen buffer efter ${stage(m[1]!)} til partierne, mens spiretesten står på; trinnet er blokeret`
      : null;
  },
  waiting_for_utilities: (d) => {
    const m = d.match(/^commissioned but short of (.+)$/);
    if (!m) return null;
    const kinds = m[1]!.split(", ").map((k) => UTILITY_LABEL[k]?.toLowerCase() ?? k);
    return `Installeret, men mangler ${list(kinds)}`;
  },
  raw_write_off: (d) => {
    const m = d.match(
      new RegExp(`^(\\d+) lot\\(s\\), ${NUM} raw t not pelleted before campaign (\\d+)'s raw seed arrived$`),
    );
    return m
      ? `${lots(m[1]!)}, ${n(m[2]!)} t råvare blev ikke pilleret, før råvaren til kampagne ${m[3]} kom`
      : null;
  },
  end_of_game_write_off: (d) => {
    const m = d.match(new RegExp(`^(\\d+) lot\\(s\\), ${NUM} raw t not pelleted when the game ended$`));
    return m ? `${lots(m[1]!)}, ${n(m[2]!)} t råvare var ikke pilleret, da spillet sluttede` : null;
  },
  forced_legacy_removal: (d) => {
    const m = d.match(
      /^legacy (\w+) removed in round (\d+): no removal was scheduled by the deadline \(round (\d+)\)$/,
    );
    return m
      ? `Den eksisterende linje til ${stage(m[1]!)} er fjernet i runde ${m[2]}: ` +
          `ingen fjernelse var planlagt inden fristen (runde ${m[3]})`
      : null;
  },
  below_germination: (d) => {
    const m = d.match(/^below the minimum germination for sale, stopped: (.+)$/);
    if (!m) return null;
    const parts = m[1]!.split("; ").map((part) => {
      const p = part.match(new RegExp(`^after (\\w+): (\\d+) lot\\(s\\), ${NUM} raw t$`));
      return p ? `efter ${stage(p[1]!)}: ${lots(p[2]!)}, ${n(p[3]!)} t råvare` : null;
    });
    if (parts.some((p) => p === null)) return null;
    return `Under spireminimum for salg; standset ${parts.join("; ")}`;
  },
  raw_unprocessed: (d) => {
    const m = d.match(
      new RegExp(
        `^(\\d+) lot\\(s\\), ${NUM} harvested t never entered processing in the campaign; ` +
          `their purchase is booked as raw material \\(EUR ${NUM}\\)$`,
      ),
    );
    return m
      ? `${lots(m[1]!)}, ${n(m[2]!)} høstede t kom aldrig i proces i kampagnen; ` +
          `indkøbet er bogført som råvare (${n(m[3]!)} EUR)`
      : null;
  },
};

/** The event's subject: a step, a campaign, the germination tests, or an id as it is. */
function subjectText(subject: string): string {
  if (subject in STAGE_LABEL) return STAGE_LABEL[subject as FlowStage];
  const campaign = subject.match(/^campaign (\d+)$/);
  if (campaign) return `Kampagne ${campaign[1]}`;
  if (subject === "germination tests") return "Spiretest";
  return subject;
}

export function eventText(e: SimEventLike): EventText {
  const translate = DETAIL[e.kind];
  if (!translate) return { label: e.kind, subject: e.subject, detail: e.detail, translated: false };
  const detail = translate(e.detail);
  return {
    label: EVENT_LABEL[e.kind] ?? e.kind,
    subject: subjectText(e.subject),
    detail: detail ?? e.detail,
    translated: detail !== null,
  };
}
