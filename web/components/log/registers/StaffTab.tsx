"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import type { DecisionLogFile } from "@/lib/decisions";
import { eur, num } from "@/lib/labels";
import { hrefLog } from "@/lib/links";
import {
  NO_STAFF_FILTER,
  type RegistersFile,
  sortRows,
  type StaffFilter,
  staffMatches,
  staffTotals,
  type StaffView,
  staffViews,
  WAGE_LABEL,
} from "@/lib/registers";
import { markInAddress, useAddress } from "@/lib/useAddress";

import { T } from "../Cards";
import type { RegisterProps } from "./Registers";
import styles from "./registers.module.css";
import Table, { type Column, nextSort, type Sort } from "./Table";

function r(round: number | null | undefined): string {
  return round === null || round === undefined ? "–" : `r${String(round).padStart(2, "0")}`;
}

const WHY_TEXT: Record<StaffView["why"], string> = {
  decision: "",
  start: "Kerneteam fra start (scenariet)",
  none: "Ingen ansættelse i loggen",
  crews: "Skiftehold på de trin, der kører; antallet følger linjerne og skiftmønsteret",
};

export default function StaffTab({
  manifest,
  query,
  reg,
  log,
}: RegisterProps & { reg: RegistersFile; log: DecisionLogFile | null }) {
  const router = useRouter();
  const runId = manifest.run_id;
  const [filter, setFilter] = useState<StaffFilter>({
    booked: query.booked ?? "",
    role: query.role ?? "",
    now: query.now === "1",
    q: query.q ?? "",
  });
  const [sort, setSort] = useState<Sort>({ key: query.sort ?? "hired", dir: query.dir === "desc" ? "desc" : "asc" });
  const [selected, setSelected] = useState<string | null>(query.sel ?? null);
  useAddress({
    tab: "staff",
    booked: filter.booked || null,
    role: filter.role || null,
    now: filter.now ? "1" : null,
    q: filter.q.trim() || null,
    sort: sort.key === "hired" ? null : sort.key,
    dir: sort.dir === "asc" ? null : sort.dir,
    sel: selected,
  });

  const all = useMemo(() => staffViews(reg, log), [reg, log]);
  const columns: Column<StaffView>[] = [
    {
      key: "id",
      label: "ID",
      sort: (s) => s.id,
      render: (s) => <span className={styles.id}>{s.id}</span>,
    },
    {
      key: "role",
      label: "Rolle",
      sort: (s) => s.roleLabel,
      render: (s) => (
        <>
          <span className={styles.nowrap}>{s.roleLabel}</span>
          {s.name && <span className={styles.sub}>{s.name}</span>}
          {s.specialty && <span className={`${styles.sub} ${styles.clamp}`}>{s.specialty}</span>}
        </>
      ),
    },
    {
      key: "wage",
      label: "Lønklasse",
      sort: (s) => WAGE_LABEL[s.wage_class] ?? s.wage_class,
      render: (s) => <span className={styles.nowrap}>{WAGE_LABEL[s.wage_class] ?? s.wage_class}</span>,
    },
    {
      key: "hired",
      label: "Ansat",
      align: "right",
      sort: (s) => (s.operators ? 99 : s.hired_round),
      render: (s) => <span className={styles.num}>{s.operators ? (s.hired_round ? `fra ${r(s.hired_round)}` : "–") : r(s.hired_round)}</span>,
    },
    {
      key: "left",
      label: "Fratrådt",
      align: "right",
      sort: (s) => s.left_round,
      render: (s) => <span className={`${styles.num} ${s.left_round ? "" : styles.faint}`}>{r(s.left_round)}</span>,
    },
    {
      key: "hours",
      label: "Timer/md",
      align: "right",
      title: "Konsulenter betales for deres timer; alle andre for 1.924 timer om året",
      sort: (s) => s.hours_per_month,
      render: (s) =>
        s.hours_per_month ? (
          <span className={styles.num}>{num(s.hours_per_month)}</span>
        ) : (
          <span className={`${styles.num} ${styles.faint}`}>{s.operators ? "–" : "fuld tid"}</span>
        ),
    },
    {
      key: "monthly",
      label: "Pr. måned",
      align: "right",
      title: "EUR pr. måned (skiftehold: seneste runde)",
      sort: (s) => s.monthly_eur,
      render: (s) => <span className={styles.num}>{eur(s.monthly_eur)}</span>,
    },
    {
      key: "total",
      label: "Samlet til nu",
      align: "right",
      title: `EUR til og med runde ${reg.round}`,
      sort: (s) => s.to_date_eur,
      render: (s) => <span className={styles.num}>{eur(s.to_date_eur)}</span>,
    },
    {
      key: "booked",
      label: "Capex/opex",
      title: "Projektroller og konsulenter betales af capex-budgettet; driftsroller er opex",
      sort: (s) => s.booked_as,
      render: (s) => <span className={styles.mono}>{s.booked_as}</span>,
    },
    {
      key: "why",
      label: "Begrundelse",
      className: styles.wide,
      render: (s) =>
        s.rationale ? (
          <span className={styles.clamp}>
            <T t={s.rationale} language="da" />
          </span>
        ) : (
          <span className={styles.faint}>{WHY_TEXT[s.why]}</span>
        ),
    },
    {
      key: "link",
      label: "",
      render: (s) =>
        s.decision ? (
          <Link className={styles.link} href={hrefLog(runId, { focus: s.decision.key, round: s.decision.round })} title="Åbn ansættelsen i feedet">
            {r(s.decision.round)}
            <ArrowRight size={11} strokeWidth={1.5} />
          </Link>
        ) : null,
    },
  ];

  const shown = useMemo(() => {
    const kept = all.filter((s) => staffMatches(s, filter));
    const col = columns.find((c) => c.key === sort.key) ?? columns[3]!;
    return sortRows(kept, col.sort ?? (() => null), sort.dir);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- columns only render
  }, [all, filter, sort]);
  const totals = staffTotals(shown);
  const roles = useMemo(() => [...new Map(all.map((s) => [s.role, s.roleLabel])).entries()], [all]);
  const set = (key: keyof StaffFilter) => (e: { target: { value: string } }) => setFilter({ ...filter, [key]: e.target.value });
  const filtered = Boolean(filter.booked || filter.role || filter.now || filter.q.trim());

  const open = (s: StaffView) => {
    setSelected(s.key);
    markInAddress("sel", s.key);
    if (s.decision) router.push(hrefLog(runId, { focus: s.decision.key, round: s.decision.round }));
  };

  return (
    <>
      <div className={styles.bar} role="search" aria-label="Filtre for personale">
        <label className={styles.field}>
          <span className="label">Søg</span>
          <input type="search" value={filter.q} onChange={set("q")} placeholder="S-DATA-1, konsulent …" />
        </label>
        <label className={styles.field}>
          <span className="label">Rolle</span>
          <select value={filter.role} onChange={set("role")}>
            <option value="">Alle</option>
            {roles.map(([role, label]) => (
              <option key={role} value={role}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span className="label">Capex/opex</span>
          <select value={filter.booked} onChange={set("booked")}>
            <option value="">Begge</option>
            <option value="capex">Capex (projekt)</option>
            <option value="opex">Opex (drift)</option>
          </select>
        </label>
        <label className={styles.check}>
          <input type="checkbox" checked={filter.now} onChange={(e) => setFilter({ ...filter, now: e.target.checked })} />
          Kun ansatte nu
        </label>
        {filtered && (
          <button className={styles.reset} onClick={() => setFilter(NO_STAFF_FILTER)}>
            Nulstil
          </button>
        )}
        <span className={styles.count}>
          {totals.people} ansat efter {r(reg.round)}
        </span>
      </div>

      <Table
        label="Personale"
        columns={columns}
        rows={shown}
        rowKey={(s) => s.key}
        sort={sort}
        onSort={(key) => setSort(nextSort(sort, key, ["monthly", "total"].includes(key) ? "desc" : "asc"))}
        selected={selected}
        onRow={open}
        footer={
          <tr>
            <td colSpan={6}>I alt · {totals.people} ansat nu</td>
            <td data-align="right">
              <span className={styles.num}>{eur(totals.monthly)}</span>
              <span className={styles.sub}>pr. måned nu</span>
            </td>
            <td data-align="right">
              <span className={styles.num}>{eur(totals.toDate)}</span>
            </td>
            <td colSpan={3}>
              <span className={styles.num}>
                capex {eur(totals.capex)} · opex {eur(totals.opex)}
              </span>
            </td>
          </tr>
        }
      />
      <p className={styles.summary}>
        Satserne er de låste lønklasser (SPEC.md#staff-and-wages). Projektroller og konsulenter betales af capex-budgettet; vedligeholdelseschef,
        skiftledere og operatører er opex og tæller i prisen pr. enhed. Operatører ansættes ikke enkeltvis: skiftehold følger linjerne.
      </p>
    </>
  );
}
