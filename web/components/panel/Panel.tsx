"use client";

import { BookOpen, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useMemo } from "react";

import { eur, num, STAGE_LABEL } from "@/lib/labels";
import { parseMonthLog, section } from "@/lib/monthlog";
import { useView } from "@/lib/store";
import type { Manifest, RoundFile } from "@/lib/types";

import ElementCard from "./ElementCard";
import Markdown from "./Markdown";
import styles from "./panel.module.css";

const EVENT_LABEL: Record<string, string> = {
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

function Tile({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className={styles.tile}>
      <span className={styles.tileLabel}>{label}</span>
      <span className={styles.tileValue}>{value}</span>
      {sub !== undefined && <span className={styles.tileSub}>{sub}</span>}
    </div>
  );
}

function campaignTotal(rounds: Record<number, RoundFile>, data: RoundFile): number | null {
  const c = data.campaign;
  if (c === null) return null;
  let total = 0;
  for (let r = data.round; r >= 1; r--) {
    const d = rounds[r];
    if (!d) return null; // not loaded yet
    if (d.campaign !== c) break;
    total += d.report.campaign_tons_raw;
  }
  return total;
}

function RoundSummary({ data }: { data: RoundFile }) {
  const rounds = useView((s) => s.rounds);
  const setLogOpen = useView((s) => s.setLogOpen);
  const rep = data.report;
  const econ = rep.economics;
  const total = campaignTotal(rounds, data);
  const log = useMemo(() => (data.log_md ? parseMonthLog(data.log_md) : null), [data.log_md]);
  const brief = log ? section(log, "Kort fortalt") : undefined;
  const step = rep.bottleneck ? rep.steps.find((s) => s.stage === rep.bottleneck) : undefined;

  return (
    <>
      <div className={styles.tiles}>
        <Tile
          label="Pilleret"
          value={
            <>
              {num(rep.campaign_tons_raw)} <small>t</small>
            </>
          }
          sub={
            data.campaign === null
              ? "uden for kampagne"
              : `kampagne ${data.campaign}: ${total === null ? "…" : num(total)} t`
          }
        />
        <Tile
          label="Budget tilbage"
          value={
            <>
              {eur(econ.capex_budget_remaining_eur)} <small>EUR</small>
            </>
          }
          sub={`bundet ${eur(econ.committed_capex_eur)}`}
        />
        <Tile
          label="Reserve"
          value={
            data.record.reserve_eur === null ? (
              "–"
            ) : (
              <>
                {eur(data.record.reserve_eur)} <small>EUR</small>
              </>
            )
          }
          sub={
            data.record.free_after_reserve_eur === null
              ? "ikke gemt i kørslen"
              : `frit efter reserve ${eur(data.record.free_after_reserve_eur)}`
          }
        />
        <Tile
          label="Cost per unit"
          value={
            econ.cost_per_unit_eur === null ? (
              "–"
            ) : (
              <>
                {num(econ.cost_per_unit_eur, 2)} <small>EUR</small>
              </>
            )
          }
          sub={`${num(econ.units_sold)} solgt`}
        />
        <Tile
          label="Industri 4.5"
          value={
            <>
              {rep.industry45_met}
              <small>/7</small>
            </>
          }
          sub={
            <span className={styles.marks} aria-label={`${rep.industry45_met} af 7 opfyldt`}>
              {rep.industry45.map((r) => (
                <i key={r.requirement} data-met={r.met || undefined} title={r.reason} />
              ))}
            </span>
          }
        />
        <Tile
          label="Hændelser"
          value={rep.events.length}
          sub={`${rep.accepted_decisions.length} beslutninger${
            rep.rejected_decisions.length ? ` · ${rep.rejected_decisions.length} afvist` : ""
          }`}
        />
      </div>

      {rep.bottleneck && (
        <div className={styles.bottleneck}>
          <span className={styles.tileLabel}>Flaskehals</span>
          <span className="accent">{STAGE_LABEL[rep.bottleneck]}</span>
          {step && (
            <span className="mono muted">
              {step.equipment === "legacy" ? "eksisterende linje" : "ny linje"} ·{" "}
              {num(step.utilization * 100)} % udnyttet
            </span>
          )}
        </div>
      )}

      {rep.events.length > 0 && (
        <ul className={styles.events}>
          {rep.events.slice(0, 5).map((e, i) => (
            <li key={i}>
              <span className={styles.eventKind}>{EVENT_LABEL[e.kind] ?? e.kind}</span>
              <span className="mono">{e.subject}</span>
              <span className={styles.eventDetail}>{e.detail}</span>
            </li>
          ))}
          {rep.events.length > 5 && <li className="muted">+ {rep.events.length - 5} flere</li>}
        </ul>
      )}

      <div className={styles.brief}>
        <span className={styles.tileLabel}>Kort fortalt</span>
        {brief ? (
          <Markdown text={brief.body} className={styles.briefText} />
        ) : (
          <p className="muted">Ingen månedslog for denne runde.</p>
        )}
        {log && (
          <button className={styles.readLog} onClick={() => setLogOpen(true)}>
            <BookOpen size={15} strokeWidth={1.25} />
            <span>Læs hele månedsloggen</span>
          </button>
        )}
      </div>
    </>
  );
}

export default function Panel({ manifest }: { manifest: Manifest }) {
  const round = useView((s) => s.round);
  const data = useView((s) => s.rounds[s.round]);
  const selectedId = useView((s) => s.selectedId);
  const panelOpen = useView((s) => s.panelOpen);
  const setPanelOpen = useView((s) => s.setPanelOpen);
  const select = useView((s) => s.select);

  const cal = manifest.calendar.find((c) => c.round === round);
  const build = manifest.build_windows.some((w) => w.first_round <= round && round <= w.last_round);
  const context = [
    cal?.campaign ? `Kampagne ${cal.campaign}` : build ? "Byggevindue" : null,
    round === manifest.legacy_removal_deadline_round ? "legacy-frist" : null,
  ]
    .filter(Boolean)
    .join(" · ");

  if (!panelOpen) {
    return (
      <button className={styles.reopen} onClick={() => setPanelOpen(true)} aria-label="Vis panel">
        <PanelRightOpen size={18} strokeWidth={1.25} />
      </button>
    );
  }

  return (
    <aside className={styles.panel}>
      <div className={styles.head}>
        <div>
          <span className="label">Runde {round}</span>
          <div className={styles.context}>{context || " "}</div>
        </div>
        <div className={styles.headRight}>
          {data?.record.mode && (
            <span className="mono muted">
              {data.record.mode === "full" ? "fuld" : "let"}
              {data.record.cost_usd !== null && ` · $${num(data.record.cost_usd, 2)}`}
            </span>
          )}
          <button onClick={() => setPanelOpen(false)} aria-label="Skjul panel" className={styles.icon}>
            <PanelRightClose size={17} strokeWidth={1.25} />
          </button>
        </div>
      </div>
      <div className={styles.body}>
        {!data ? (
          <p className="muted">Indlæser …</p>
        ) : selectedId ? (
          <ElementCard manifest={manifest} data={data} id={selectedId} onBack={() => select(null)} />
        ) : (
          <RoundSummary data={data} />
        )}
      </div>
    </aside>
  );
}
