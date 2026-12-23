"use client";

import { ArrowLeft } from "lucide-react";

import {
  CATEGORY_LABEL,
  eur,
  num,
  STAGE_LABEL,
  STATUS_LABEL,
  UTILITY_LABEL,
  UTILITY_UNIT,
  zoneName,
} from "@/lib/labels";
import { layoutFor } from "@/lib/layout";
import { lineNumbers, lineTone, TONE_COLOR, TONE_LABEL } from "@/lib/lines";
import { visualStatus } from "@/lib/status";
import type { Manifest, PlacedElement, RoundFile, ZoneElement } from "@/lib/types";

import FigureRow from "./FigureRow";
import History from "./History";
import styles from "./panel.module.css";

function Milestones({ items }: { items: [string, number | null | undefined][] }) {
  return (
    <ol className={styles.milestones}>
      {items.map(([label, round]) => (
        <li key={label}>
          <span className={styles.figureLabel}>{label}</span>
          <span className="mono">{round ? `runde ${round}` : "–"}</span>
        </li>
      ))}
    </ol>
  );
}

function Header({
  kicker,
  title,
  sub,
  status,
  onBack,
}: {
  kicker: string;
  title: string;
  sub?: string;
  status: string;
  onBack: () => void;
}) {
  return (
    <div className={styles.cardHead}>
      <button className={styles.back} onClick={onBack}>
        <ArrowLeft size={14} strokeWidth={1.25} />
        <span>Runden</span>
      </button>
      <span className="label">{kicker}</span>
      <h2 className={styles.cardTitle}>{title}</h2>
      {sub && <p className={styles.cardSub}>{sub}</p>}
      <p className={styles.status}>
        <span className={styles.statusDot} data-status={status} />
        {STATUS_LABEL[status as keyof typeof STATUS_LABEL] ?? status}
      </p>
    </div>
  );
}

/** Where the 3D view puts the element, when that is not simply its place in its zone:
 * no room (the overflow row), mounted on its machine, drawn at cabinet size, or standing
 * in another zone than its line. */
function Placement({ manifest, id }: { manifest: Manifest; id: string }) {
  const box = layoutFor(manifest).items.get(id);
  if (!box) return null;
  const zones = manifest.elements.filter((e): e is ZoneElement => e.kind === "zone");
  const zone = (zid: string | null | undefined) => {
    const z = zones.find((x) => x.id === zid);
    return z ? zoneName(z, zones) : (zid ?? "–");
  };
  const away = manifest.space_warnings?.find((w) => w.kind === "away_from_line" && w.id === id);
  const notes: string[] = [];
  if (box.overflow && !box.mountedOn) {
    notes.push(
      `Ingen plads i ${zone(box.zoneId)}: vist formindsket (${num(box.scale * 100, 0)} %) i overløbsrækken ` +
        "langs forvæggen. Simulatoren har intet pladstjek; eksporten advarer om det.",
    );
  }
  if (box.mountedOn) notes.push(`Monteret på ${box.mountedOn} i 3D (samme zone).`);
  if (box.enlarged) notes.push("Vist i skabsstørrelse, så det kan ses; de rigtige mål står herunder.");
  if (away && away.kind === "away_from_line") {
    notes.push(
      `Står i ${zone(away.zone_id)} i modellen, men ${away.line_id ? `linjen ${away.line_id}s maskine` : `${away.hosts[0]}`} ` +
        `står i ${away.host_zones.map(zone).join(", ")}. Simulatoren tjekker ikke, hvor udstyr står.`,
    );
  }
  return (
    <>
      {notes.map((n) => (
        <p key={n} className={styles.note}>
          {n}
        </p>
      ))}
    </>
  );
}

export default function ElementCard({
  manifest,
  data,
  id,
  onBack,
}: {
  manifest: Manifest;
  data: RoundFile | undefined;
  id: string;
  onBack: () => void;
}) {
  const element = manifest.elements.find(
    (e): e is PlacedElement => e.id === id && e.kind !== "building" && e.kind !== "zone",
  );
  if (!element) return null;
  const status = visualStatus(element, data);
  const state = data?.state;
  const zones = manifest.elements.filter((e): e is ZoneElement => e.kind === "zone");
  const zoneLabel = (id: string | null | undefined) => {
    const zone = zones.find((z) => z.id === id);
    return zone ? zoneName(zone, zones) : (id ?? "udendørs");
  };

  if (element.kind === "machine") {
    const machine = state?.machines.find((m) => m.id === id);
    const spec = state?.machine_catalog.find((s) => s.id === element.spec_id);
    const derived = data?.derived.machines.find((m) => m.id === id);
    if (!spec) {
      return (
        <div className={styles.card}>
          <Header kicker={id} title={id} status={status} onBack={onBack} />
          <p className="muted">Maskinen findes ikke i denne runde.</p>
          <History manifest={manifest} elementId={id} />
        </div>
      );
    }
    const dims = `${num(spec.width_m.value, 2)} × ${num(spec.depth_m.value, 2)} × ${num(spec.height_m.value, 2)}`;
    const lineId = machine?.line_id ?? element.line_id;
    const lineNo = lineId ? lineNumbers(data).get(lineId) : undefined;
    const tone = lineTone(lineNo);
    return (
      <div className={styles.card}>
        <Header
          kicker={`${CATEGORY_LABEL[spec.category] ?? spec.category}${spec.stage ? ` · ${STAGE_LABEL[spec.stage]}` : ""}`}
          title={spec.model}
          sub={spec.manufacturer}
          status={status}
          onBack={onBack}
        />
        <p className={styles.line}>
          <i style={{ background: TONE_COLOR[tone] }} />
          <span>{lineNo ? TONE_LABEL[tone] : "Ingen linje (fælles udstyr)"}</span>
          {lineId && <span className="mono muted">{lineId}</span>}
          <span className="muted">· {zoneLabel(machine?.zone_id ?? element.zone_id)}</span>
        </p>
        {derived && derived.short_of.length > 0 && (
          <p className={styles.note}>
            Mangler forsyning: {derived.short_of.map((k) => UTILITY_LABEL[k] ?? k).join(", ")}
          </p>
        )}
        <Placement manifest={manifest} id={id} />
        <Milestones
          items={[
            ["Bestilt", machine?.ordered_round],
            ["Leveret", derived?.delivery_round],
            ["Installation", derived?.install_round],
            ["I drift", derived?.ready_round],
          ]}
        />
        <div className={styles.group}>
          <FigureRow label="Pris" figure={spec.price_eur} unit="EUR" />
          <FigureRow label="Kapacitet" figure={spec.capacity_t_per_h} unit="t/h" digits={2} />
          <FigureRow label="El" figure={spec.power_kw} unit="kW" digits={1} />
          <FigureRow label="Varme" figure={spec.heat_kw} unit="kW" digits={1} />
          <FigureRow label="Trykluft" figure={spec.compressed_air_nm3_per_h} unit="Nm³/h" />
          <FigureRow label="Udsugning" figure={spec.extraction_m3_per_h} unit="m³/h" />
          <FigureRow label="Leveringstid" figure={spec.lead_time_months} unit="mdr." digits={1} />
          <FigureRow label="Idriftsættelse" figure={spec.commissioning_months} unit="mdr." digits={1} />
          <FigureRow label="Vedligehold" figure={spec.maintenance_eur_per_year} unit="EUR/år" />
          <FigureRow label="Levetid" figure={spec.useful_life_years} unit="år" />
        </div>
        <dl className={styles.facts}>
          <dt>Mål (B × D × H)</dt>
          <dd className="mono">{dims} m</dd>
          <dt>ATEX</dt>
          <dd className="mono">{spec.atex_rating.replace("_", " ")}</dd>
          <dt>Maskine · spec</dt>
          <dd className="mono">
            {id} · {spec.id}
          </dd>
        </dl>
        <History manifest={manifest} elementId={id} />
      </div>
    );
  }

  if (element.kind === "legacy") {
    const step = state?.process_steps.find((s) => s.stage === element.stage);
    const legacy = step?.legacy;
    return (
      <div className={styles.card}>
        <Header
          kicker="Eksisterende udstyr"
          title={STAGE_LABEL[element.stage]}
          sub="Dagens linje, kørt som en sort boks"
          status={status}
          onBack={onBack}
        />
        <p className={styles.line}>
          <i style={{ background: TONE_COLOR.legacy }} />
          <span>{TONE_LABEL.legacy}</span>
          <span className="muted">· {zoneLabel(legacy?.zone_id ?? element.zone_id)}</span>
        </p>
        <Milestones items={[["Fjernes", legacy?.removal_round]]} />
        <div className={styles.group}>
          <FigureRow
            label="Kapacitet"
            figure={legacy?.capacity_t_per_campaign}
            unit="t/kampagne"
          />
          <FigureRow label="Operatører pr. skift" figure={legacy?.operators_per_shift} digits={1} />
        </div>
        <p className={styles.note}>
          Modellen har ingen mål for de eksisterende linjer; størrelsen i 3D er skematisk.
        </p>
        <History manifest={manifest} elementId={id} />
      </div>
    );
  }

  if (element.kind === "utility") {
    const unit = state?.utilities.units.find((u) => u.id === id);
    const derived = data?.derived.utility_units.find((u) => u.id === id);
    return (
      <div className={styles.card}>
        <Header
          kicker={`Forsyning · ${UTILITY_LABEL[element.utility_kind] ?? element.utility_kind}`}
          title={unit?.description ?? id}
          status={status}
          onBack={onBack}
        />
        <Milestones
          items={[
            ["Bestilt", unit?.ordered_round],
            ["Leveret", derived?.delivery_round],
            ["I drift", derived?.ready_round],
          ]}
        />
        <div className={styles.group}>
          <FigureRow label="Kapacitet" figure={unit?.capacity} unit={UTILITY_UNIT[element.utility_kind]} />
          <FigureRow label="Pris" figure={unit?.price_eur} unit="EUR" />
          <FigureRow label="Leveringstid" figure={unit?.lead_time_months} unit="mdr." digits={1} />
          <FigureRow label="Idriftsættelse" figure={unit?.commissioning_months} unit="mdr." digits={1} />
          <FigureRow label="Vedligehold" figure={unit?.maintenance_eur_per_year} unit="EUR/år" />
          <FigureRow label="Levetid" figure={unit?.useful_life_years} unit="år" />
        </div>
        <p className={styles.note}>Forsyningsenheder har ingen mål i modellen; størrelsen er skematisk.</p>
        <Placement manifest={manifest} id={id} />
        <History manifest={manifest} elementId={id} />
      </div>
    );
  }

  const buf = state?.buffers.find((b) => b.id === id);
  const derived = data?.derived.buffers.find((b) => b.id === id);
  return (
    <div className={styles.card}>
      <Header
        kicker={`Buffer · ${element.buffer_kind}`}
        title={buf?.name ?? id}
        sub={`${element.from_stage ? STAGE_LABEL[element.from_stage] : "–"} → ${
          element.to_stage ? STAGE_LABEL[element.to_stage] : "–"
        }`}
        status={status}
        onBack={onBack}
      />
      <Milestones items={[["Bestilt", buf?.ordered_round], ["Klar", derived?.ready_round]]} />
      <div className={styles.group}>
        <FigureRow label="Kapacitet" figure={buf?.capacity_t} unit="t" />
        <FigureRow label="Pris" figure={buf?.price_eur} unit="EUR" format={eur} />
        <FigureRow label="Leveringstid" figure={buf?.lead_time_months} unit="mdr." digits={1} />
      </div>
      <p className={styles.note}>Buffere har ingen mål i modellen; størrelsen i 3D følger kapaciteten.</p>
      <Placement manifest={manifest} id={id} />
      <History manifest={manifest} elementId={id} />
    </div>
  );
}
