"use client";

import { ArrowRight, ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { agentLabel, agentOf, type DecisionLogFile, REJECTED_BY, stageLabel } from "@/lib/decisions";
import { eur, num, STAGE_LABEL } from "@/lib/labels";
import { href3d, hrefLog } from "@/lib/links";
import {
  CONFIDENCE_LABEL,
  NO_ORDER_FILTER,
  ORDER_KIND_LABEL,
  ORDER_STATUS_LABEL,
  type OrderFilter,
  orderMatches,
  orderTotals,
  type OrderView,
  orderViews,
  type RegistersFile,
  sortRows,
  supplierName,
} from "@/lib/registers";
import { markInAddress, useAddress } from "@/lib/useAddress";

import type { RegisterProps } from "./Registers";
import styles from "./registers.module.css";
import Table, { type Column, nextSort, type Sort } from "./Table";

const STAGE_ORDER = Object.keys(STAGE_LABEL);
const CONFIDENCE_ORDER = ["low", "medium", "high", "source"];
const STATUS_ORDER = ["rejected", "planned", "on_order", "under_construction", "in_storage", "commissioning", "waiting_for_utilities", "ready", "operational"];

function r(round: number | null | undefined): string {
  return round === null || round === undefined ? "–" : `r${String(round).padStart(2, "0")}`;
}

function rank(list: string[], value: string | null): number | null {
  if (!value) return null;
  const i = list.indexOf(value);
  return i < 0 ? list.length : i;
}

/** Where a row opens: the element in 3D when it stands in the plant, else its card in
 * the feed; the other one is the row's small link. */
function targets(o: OrderView, runId: string, placed: Set<string>, round: number) {
  const card = o.decision ? hrefLog(runId, { focus: o.decision.key, round: o.decision.round }) : null;
  const scene = !o.rejected && placed.has(o.id) ? href3d(runId, round, o.id) : null;
  return scene ? { primary: scene, secondary: card, secondaryLabel: "log" } : { primary: card, secondary: null, secondaryLabel: "" };
}

export default function OrdersTab({
  manifest,
  query,
  reg,
  log,
}: RegisterProps & { reg: RegistersFile; log: DecisionLogFile | null }) {
  const router = useRouter();
  const runId = manifest.run_id;
  const [filter, setFilter] = useState<OrderFilter>({
    kind: query.kind ?? "",
    status: query.status ?? "",
    stage: query.stage ?? "",
    q: query.q ?? "",
    rejected: query.rejected === "1",
  });
  const [sort, setSort] = useState<Sort>({ key: query.sort ?? "ordered", dir: query.dir === "desc" ? "desc" : "asc" });
  const [selected, setSelected] = useState<string | null>(query.sel ?? null);
  useAddress({
    tab: "orders",
    kind: filter.kind || null,
    status: filter.status || null,
    stage: filter.stage || null,
    q: filter.q.trim() || null,
    rejected: filter.rejected ? "1" : null,
    sort: sort.key === "ordered" ? null : sort.key,
    dir: sort.dir === "asc" ? null : sort.dir,
    sel: selected,
  });

  const all = useMemo(() => orderViews(reg, log, manifest), [reg, log, manifest]);
  const placed = useMemo(
    () => new Set(manifest.elements.filter((e) => e.kind === "machine" || e.kind === "utility" || e.kind === "buffer").map((e) => e.id)),
    [manifest],
  );
  const last = manifest.rounds[manifest.rounds.length - 1] ?? reg.round;

  const columns: Column<OrderView>[] = [
    {
      key: "id",
      label: "ID",
      sort: (o) => o.id,
      render: (o) => <span className={styles.id}>{o.id}</span>,
    },
    {
      key: "what",
      label: "Hvad",
      className: styles.cap,
      sort: (o) => o.what,
      render: (o) => (
        <>
          <span className={styles.clamp} title={o.what}>
            {o.what}
          </span>
          <span className={styles.sub}>{ORDER_KIND_LABEL[o.kind]}</span>
        </>
      ),
    },
    {
      key: "supplier",
      label: "Leverandør",
      title: "Leverandør og model",
      className: styles.cap,
      sort: (o) => (o.supplier ? supplierName(o.supplier) : null),
      render: (o) =>
        o.supplier ? (
          <>
            <span className={styles.clamp} title={o.supplier}>
              {supplierName(o.supplier)}
            </span>
            {o.model && o.model !== o.what && <span className={`${styles.sub} ${styles.clamp}`}>{o.model}</span>}
          </>
        ) : (
          <span className={styles.faint}>–</span>
        ),
    },
    {
      key: "stage",
      label: "Trin",
      title: "Procestrin og linje",
      sort: (o) => rank(STAGE_ORDER, o.stage),
      render: (o) => (
        <>
          <span className={styles.nowrap}>{o.stage ? stageLabel(o.stage) : <span className={styles.faint}>–</span>}</span>
          {o.line_id && <span className={`${styles.sub} ${styles.mono}`}>{o.line_id}</span>}
        </>
      ),
    },
    {
      key: "ordered",
      label: "Bestilt",
      align: "right",
      title: "Bestilt i runde (afviste: afvist i runde)",
      sort: (o) => o.ordered_round ?? o.rejected_round,
      render: (o) =>
        o.rejected ? (
          <span className={styles.num}>
            {r(o.rejected_round)}
            <span className={styles.sub}>afvist</span>
          </span>
        ) : (
          <span className={styles.num}>{r(o.ordered_round)}</span>
        ),
    },
    {
      key: "delivery",
      label: "Levering",
      align: "right",
      title: "Forventet levering (maskiner og forsyning); buffere og bygninger: se klar",
      sort: (o) => o.delivery_round,
      render: (o) => (
        <span className={styles.num}>
          {r(o.delivery_round)}
          {o.delay_rounds > 0 && <span className={styles.sub}>+{o.delay_rounds} forsinket</span>}
        </span>
      ),
    },
    {
      key: "ready",
      label: "Klar",
      align: "right",
      title: "Klar til drift i runde",
      sort: (o) => o.ready_round,
      render: (o) => <span className={styles.num}>{r(o.ready_round)}</span>,
    },
    {
      key: "status",
      label: "Status",
      title: `Status efter runde ${last}`,
      sort: (o) => rank(STATUS_ORDER, o.status),
      render: (o) =>
        o.rejected ? (
          <>
            <span className={styles.nowrap}>afvist</span>
            {o.rejected_by && <span className={`${styles.sub} ${styles.nowrap}`}>af {REJECTED_BY[o.rejected_by]}</span>}
          </>
        ) : (
          <span className={styles.nowrap}>{ORDER_STATUS_LABEL[o.status] ?? o.status}</span>
        ),
    },
    {
      key: "price",
      label: "Est. pris",
      align: "right",
      title: "Prisen ved bestilling, EUR (estimat eller kilde)",
      sort: (o) => o.price?.value,
      render: (o) => (
        <span className={styles.num}>
          {eur(o.price?.value)}
          {o.price?.interval && (
            <span className={styles.sub}>
              {eur(o.price.interval[0])}–{eur(o.price.interval[1])}
            </span>
          )}
        </span>
      ),
    },
    {
      key: "final",
      label: "Endelig",
      align: "right",
      title: "Endelig pris, når prisen er endelig (maskiner ved levering, resten når klar), og overskridelsen",
      sort: (o) => o.final_price_eur,
      render: (o) =>
        o.rejected ? (
          <span className={styles.faint}>–</span>
        ) : o.price_final ? (
          <span className={styles.num}>
            {eur(o.final_price_eur)}
            <span className={styles.sub}>
              {o.overrun_eur > 0 ? `+${eur(o.overrun_eur)} (${num((o.overrun_share ?? 0) * 100, 0)} %)` : "ingen overskridelse"}
            </span>
          </span>
        ) : (
          <span className={`${styles.num} ${styles.faint}`}>åben</span>
        ),
    },
    {
      key: "confidence",
      label: "Sikkerhed",
      sort: (o) => rank(CONFIDENCE_ORDER, o.confidence),
      render: (o) => (o.confidence ? CONFIDENCE_LABEL[o.confidence] : <span className={styles.faint}>–</span>),
    },
    {
      key: "reserve",
      label: "Reserve",
      align: "right",
      title: "Controllerens reserve for en estimeret pris, til prisen er endelig",
      sort: (o) => o.reserve?.eur,
      render: (o) => {
        if (o.rejected) return <span className={styles.faint}>–</span>;
        if (!o.reserve) return <span className={`${styles.num} ${styles.faint}`}>{o.reserve_known ? "ingen" : "–"}</span>;
        return (
          <span className={styles.num}>
            {eur(o.reserve.eur)}
            <span className={styles.sub}>
              {num(o.reserve.share * 100, 0)} % · {o.reserve.released_round ? `frigivet ${r(o.reserve.released_round)}` : "holdes"}
            </span>
          </span>
        );
      },
    },
    {
      key: "who",
      label: "Foreslået",
      title: "Foreslået af (forslag)",
      sort: (o) => o.proposed_by[0],
      render: (o) =>
        o.proposed_by.length ? (
          <>
            <span className={styles.id}>{o.proposed_by.join(", ")}</span>
            <span className={`${styles.sub} ${styles.nowrap}`}>{agentLabel(agentOf(o.proposed_by[0]!)) ?? ""}</span>
          </>
        ) : (
          <span className={styles.faint}>–</span>
        ),
    },
    {
      key: "link",
      label: "",
      render: (o) => {
        const t = targets(o, runId, placed, last);
        return t.secondary ? (
          <Link className={styles.link} href={t.secondary} title="Åbn beslutningen i feedet">
            {t.secondaryLabel}
            <ArrowRight size={11} strokeWidth={1.5} />
          </Link>
        ) : t.primary && !o.rejected && placed.has(o.id) ? (
          <span className={styles.link}>
            3D
            <ArrowUpRight size={11} strokeWidth={1.5} />
          </span>
        ) : null;
      },
    },
  ];

  const shown = useMemo(() => {
    const kept = all.filter((o) => orderMatches(o, filter));
    const col = columns.find((c) => c.key === sort.key) ?? columns[4]!;
    return sortRows(kept, col.sort ?? (() => null), sort.dir);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- columns only render
  }, [all, filter, sort]);
  const totals = orderTotals(shown);
  const budget = reg.capex_budget_eur;
  const rejectedCount = all.filter((o) => o.rejected).length;

  const options = useMemo(() => {
    const kinds = [...new Set(all.map((o) => o.kind))];
    const statuses = [...new Set(all.filter((o) => !o.rejected).map((o) => o.status))].sort(
      (a, b) => (rank(STATUS_ORDER, a) ?? 99) - (rank(STATUS_ORDER, b) ?? 99),
    );
    const stages = [...new Set(all.map((o) => o.stage).filter((s): s is string => Boolean(s)))].sort(
      (a, b) => (rank(STAGE_ORDER, a) ?? 99) - (rank(STAGE_ORDER, b) ?? 99),
    );
    return { kinds, statuses, stages };
  }, [all]);

  const open = (o: OrderView) => {
    setSelected(o.key);
    markInAddress("sel", o.key);
    const t = targets(o, runId, placed, last);
    if (t.primary) router.push(t.primary);
  };
  const set = (key: keyof OrderFilter) => (e: { target: { value: string } }) => setFilter({ ...filter, [key]: e.target.value });
  const filtered = Boolean(filter.kind || filter.status || filter.stage || filter.q.trim() || filter.rejected);

  return (
    <>
      <div className={styles.bar} role="search" aria-label="Filtre for bestillinger">
        <label className={styles.field}>
          <span className="label">Søg</span>
          <input type="search" value={filter.q} onChange={set("q")} placeholder="M-PEL-1, Cimbria, S-OT …" />
        </label>
        <label className={styles.field}>
          <span className="label">Type</span>
          <select value={filter.kind} onChange={set("kind")}>
            <option value="">Alle</option>
            {options.kinds.map((k) => (
              <option key={k} value={k}>
                {ORDER_KIND_LABEL[k]}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span className="label">Status</span>
          <select value={filter.status} onChange={set("status")}>
            <option value="">Alle</option>
            {options.statuses.map((s) => (
              <option key={s} value={s}>
                {ORDER_STATUS_LABEL[s] ?? s}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span className="label">Procestrin</span>
          <select value={filter.stage} onChange={set("stage")}>
            <option value="">Alle</option>
            {options.stages.map((s) => (
              <option key={s} value={s}>
                {stageLabel(s)}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.check}>
          <input
            type="checkbox"
            checked={filter.rejected}
            onChange={(e) => setFilter({ ...filter, rejected: e.target.checked })}
          />
          Vis afviste ({rejectedCount})
        </label>
        {filtered && (
          <button className={styles.reset} onClick={() => setFilter(NO_ORDER_FILTER)}>
            Nulstil
          </button>
        )}
        <span className={styles.count}>
          {totals.count} {totals.count === 1 ? "bestilling" : "bestillinger"}
          {filter.rejected ? ` · ${shown.length - totals.count} afviste` : ""}
        </span>
      </div>

      <Table
        label="Bestillinger"
        columns={columns}
        rows={shown}
        rowKey={(o) => o.key}
        sort={sort}
        onSort={(key) => setSort(nextSort(sort, key, ["price", "final", "reserve"].includes(key) ? "desc" : "asc"))}
        selected={selected}
        onRow={open}
        rowState={(o) => ({ muted: o.rejected })}
        footer={
          <tr>
            <td colSpan={8}>
              I alt · {totals.count} {totals.count === 1 ? "bestilling" : "bestillinger"}
              {filter.rejected ? " (afviste tæller ikke)" : ""}
            </td>
            <td data-align="right">
              <span className={styles.num}>{eur(totals.estimated)}</span>
              <span className={styles.sub}>estimeret</span>
            </td>
            <td data-align="right">
              <span className={styles.num}>{eur(totals.capex)}</span>
              <span className={styles.sub}>+{eur(totals.overrun)} overskridelser</span>
            </td>
            <td />
            <td data-align="right">
              <span className={styles.num}>{eur(totals.reserveHeld)}</span>
              <span className={styles.sub}>holdes nu</span>
            </td>
            <td colSpan={2} />
          </tr>
        }
      />
      <p className={styles.summary}>
        Capex-budget <strong>{eur(budget)} EUR</strong> · bestillingerne her binder <strong>{eur(totals.capex)} EUR</strong> (
        {num((totals.capex / budget) * 100, 1)} %) · løn til projektteamet og konsulenter står under Personale. Priser er
        endelige ved levering (maskiner) eller når enheden er klar (forsyning, buffere, bygninger).
      </p>
    </>
  );
}
