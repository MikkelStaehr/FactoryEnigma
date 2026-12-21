"use client";

import { ArrowRight, ChevronDown } from "lucide-react";
import Link from "next/link";
import { Fragment, useMemo, useState } from "react";

import { agentLabel, type DecisionLogFile, RESEARCH_STATUS, stageLabel } from "@/lib/decisions";
import { eur, num, STAGE_LABEL } from "@/lib/labels";
import { hrefLog } from "@/lib/links";
import {
  type CatalogPage,
  CONFIDENCE_LABEL,
  NO_RESEARCH_FILTER,
  type PriceCategory,
  type PriceItem,
  priceCategoryLabel,
  type RegistersFile,
  type ResearchFilter,
  researchViewMatches,
  type ResearchView,
  researchViews,
  sortRows,
  supplierGroups,
} from "@/lib/registers";
import { markInAddress, useAddress } from "@/lib/useAddress";

import { T } from "../Cards";
import type { RegisterProps } from "./Registers";
import styles from "./registers.module.css";
import Table, { type Column, nextSort, type Sort } from "./Table";

const STAGE_ORDER = Object.keys(STAGE_LABEL);
const STATUS_ORDER = ["found", "partial", "nothing_found", "not_done"];

function r(round: number | null | undefined): string {
  return round === null || round === undefined ? "–" : `r${String(round).padStart(2, "0")}`;
}

function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function rank(list: string[], value: string | null): number | null {
  if (!value) return null;
  const i = list.indexOf(value);
  return i < 0 ? list.length : i;
}

function value(v: number, unit?: string | null): string {
  const digits = Math.abs(v) >= 100 ? 0 : 2;
  return unit ? `${num(v, digits)} ${unit}` : num(v, digits);
}

// ------------------------------------------------------------------ the tasks

function TaskDetail({ v, runId }: { v: ResearchView; runId: string }) {
  const t = v.entry;
  return (
    <div className={styles.detail}>
      <p>
        <span className="label">Hvorfor </span>
        <T t={t.why} language="da" />
      </p>
      {t.result.original && (
        <p>
          <span className="label">Resultat </span>
          <T t={t.result} language="da" />
        </p>
      )}
      {t.for_order && (
        <p>
          <span className="label">Til bestillingen </span>
          <span className="mono">{t.for_order}</span>
        </p>
      )}
      {t.queries.length > 0 && (
        <p>
          <span className="label">Søgninger </span>
          {t.queries.map((q) => `«${q}»`).join(" · ")}
        </p>
      )}
      {t.sources.length > 0 && (
        <ul>
          {t.sources.map((s) => (
            <li key={s.url}>
              <a href={s.url} target="_blank" rel="noreferrer noopener">
                {s.title ?? host(s.url)}
              </a>
              <span className={styles.sub}>{host(s.url)}</span>
            </li>
          ))}
        </ul>
      )}
      {v.used.length > 0 && (
        <div>
          <span className="label">Brugt i </span>
          <ul>
            {v.used.map((u) => (
              <li key={u.key}>
                <Link className={styles.link} href={hrefLog(runId, { focus: u.key, round: u.round })}>
                  {r(u.round)} · {u.label}
                  <ArrowRight size={11} strokeWidth={1.5} />
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ the catalog pages

function PageRow({ page, runId }: { page: CatalogPage; runId: string }) {
  const [open, setOpen] = useState(false);
  const models = page.products.map((p) => p.model).filter(Boolean);
  const kinds = [...new Set(page.products.map((p) => p.kind).filter(Boolean))];
  const stages = [...new Set(page.products.flatMap((p) => p.stages))];
  const figures = page.products.flatMap((p) => p.figures.map((f) => ({ ...f, model: p.model })));
  const own = page.run_id === runId;
  return (
    <>
      <tr className={styles.row} data-open={open || undefined} onClick={(e) => !(e.target as HTMLElement).closest("a") && setOpen(!open)}>
        <td className={styles.wide}>
          <a href={page.url} target="_blank" rel="noreferrer noopener" title={page.url}>
            {page.title ?? (models.join(", ") || host(page.url))}
          </a>
          {page.pdf && <span className={styles.tag}>PDF</span>}
          <span className={styles.sub}>{kinds.join(" · ")}</span>
        </td>
        <td className={styles.cap}>
          <span className={styles.clamp}>{models.join(", ") || "–"}</span>
        </td>
        <td>
          <span className={styles.clamp}>{stages.map(stageLabel).join(", ") || "–"}</span>
        </td>
        <td data-align="right">
          <span className={styles.num}>{figures.length}</span>
        </td>
        <td>
          <span className={styles.num}>{page.fetched ?? "–"}</span>
          <span className={styles.sub}>
            {own ? `denne kørsel · ${r(page.round)} · ${page.agent_id ?? ""}` : "anden kørsel"}
          </span>
        </td>
        <td>
          <ChevronDown className={styles.chevron} size={13} strokeWidth={1.25} />
        </td>
      </tr>
      {open && (
        <tr className={styles.expanded}>
          <td colSpan={6}>
            <div className={styles.detail}>
              {figures.length > 0 && (
                <div className={styles.figures}>
                  {figures.map((f, i) => (
                    <Fragment key={i}>
                      <span title={f.note ?? undefined}>
                        {f.name}
                        {page.products.length > 1 && f.model ? <span className={styles.faint}> · {f.model}</span> : null}
                        {f.note ? <span className={styles.faint}> · {f.note}</span> : null}
                      </span>
                      <span>{value(f.value, f.unit)}</span>
                    </Fragment>
                  ))}
                </div>
              )}
              {page.notes && <p lang="en">{page.notes}</p>}
              {!own && page.run_id && <p className={styles.faint}>Hentet i kørsel {page.run_id}, runde {page.round}.</p>}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function Catalog({ reg, runId, q, stage }: { reg: RegistersFile; runId: string; q: string; stage: string }) {
  const groups = supplierGroups(reg.catalog.pages, q, stage);
  const pages = groups.reduce((n, g) => n + g.pages.length, 0);
  return (
    <section className={styles.section}>
      <div className={styles.sectionHead}>
        <h2>Leverandører og datablade</h2>
        <p className="mono">
          {pages} {pages === 1 ? "side" : "sider"} fra {groups.length} {groups.length === 1 ? "leverandør" : "leverandører"} ·{" "}
          {reg.catalog.pages_dir}
        </p>
      </div>
      <p className={styles.note}>
        Research-kataloget: et teknisk udtræk af hver side, teamet har hentet, delt mellem runder og kørsler. Siderne følger søgningen og
        procestrinnet ovenfor. Klik på en side for dens tal.
      </p>
      {groups.length === 0 ? (
        <p className={styles.empty}>Ingen sider passer til filtrene.</p>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table} aria-label="Research-kataloget">
            <thead>
              <tr>
                {["Side", "Model", "Trin", "Tal", "Hentet", ""].map((h, i) => (
                  <th key={i} data-align={h === "Tal" ? "right" : undefined}>
                    <span className={styles.headLabel}>{h}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <Fragment key={g.supplier}>
                  <tr className={styles.group}>
                    <td colSpan={6}>
                      {g.supplier} <span className="mono">· {g.pages.length}</span>
                    </td>
                  </tr>
                  {g.pages.map((p) => (
                    <PageRow key={p.id} page={p} runId={runId} />
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ the price catalog

interface PriceRow {
  key: string;
  category: PriceCategory;
  item: PriceItem;
  index: number;
}

function Prices({ reg, query }: { reg: RegistersFile; query: Record<string, string> }) {
  const [sort, setSort] = useState<Sort>({ key: query.psort ?? "category", dir: query.pdir === "desc" ? "desc" : "asc" });
  const [open, setOpen] = useState<string | null>(null);
  useAddress({ psort: sort.key === "category" ? null : sort.key, pdir: sort.dir === "asc" ? null : sort.dir });
  const categories = reg.catalog.price_categories;
  const order = categories.map((c) => c.id);
  const answers = reg.catalog.ubs_price_answers;
  const rows: PriceRow[] = categories.flatMap((c) => c.items.map((item, index) => ({ key: `${c.id}-${index}`, category: c, item, index })));
  const columns: Column<PriceRow>[] = [
    {
      key: "category",
      label: "Kategori",
      sort: (x) => order.indexOf(x.category.id) * 100 + x.index,
      render: (x) => (
        <span className={styles.nowrap} title={x.category.name}>
          {priceCategoryLabel(x.category)}
        </span>
      ),
    },
    {
      key: "item",
      label: "Post",
      className: styles.grow,
      sort: (x) => x.item.item,
      render: (x) => (
        <span className={styles.clamp} lang="en" title={x.item.item}>
          {x.item.item}
        </span>
      ),
    },
    {
      key: "value",
      label: "Pris",
      align: "right",
      sort: (x) => x.item.value,
      render: (x) => (
        <span className={styles.num}>
          {eur(x.item.value)}
          <span className={styles.sub} lang="en">
            {x.item.unit}
          </span>
        </span>
      ),
    },
    {
      key: "interval",
      label: "Interval",
      align: "right",
      sort: (x) => (x.item.interval ? x.item.interval[1] - x.item.interval[0] : null),
      render: (x) =>
        x.item.interval ? (
          <span className={styles.num}>
            {eur(x.item.interval[0])}–{eur(x.item.interval[1])}
          </span>
        ) : (
          <span className={styles.faint}>–</span>
        ),
    },
    {
      key: "confidence",
      label: "Sikkerhed",
      sort: (x) => rank(["low", "medium", "high"], x.item.confidence ?? null),
      render: (x) => (x.item.confidence ? (CONFIDENCE_LABEL[x.item.confidence] ?? x.item.confidence) : "–"),
    },
    {
      key: "source",
      label: "Vigtigste kilde",
      sort: (x) => (x.item.sources?.[0] ? host(x.item.sources[0].url) : null),
      render: (x) => {
        const s = x.item.sources?.[0];
        return s ? (
          <a className={styles.link} href={s.url} target="_blank" rel="noreferrer noopener" title={s.gives}>
            {host(s.url)}
          </a>
        ) : (
          <span className={styles.faint}>–</span>
        );
      },
    },
    {
      key: "ubs",
      label: "UBS-svar",
      title: "Et besvaret UBS-spørgsmål om prisen har forrang for kataloget",
      sort: (x) => x.category.ubs_answers[0],
      render: (x) =>
        x.category.ubs_answers.length ? (
          <span className={styles.id} title="Har forrang for kataloget">
            {x.category.ubs_answers.join(", ")} har forrang
          </span>
        ) : (
          <span className={styles.faint}>–</span>
        ),
    },
  ];
  const col = columns.find((c) => c.key === sort.key) ?? columns[0]!;
  const shown = sortRows(rows, col.sort ?? (() => null), sort.dir);
  const named = new Set(categories.flatMap((c) => c.ubs_answers));
  return (
    <section className={styles.section}>
      <div className={styles.sectionHead}>
        <h2>Priskatalog</h2>
        <p className="mono">
          {categories.length} kategorier · {rows.length} poster · {reg.catalog.prices_file ?? "intet priskatalog"}
        </p>
      </div>
      <p className={styles.note}>
        Prisgrundlaget pr. udstyrskategori, bygget én gang og delt mellem kørsler. Teamet prissætter sine beslutninger som estimater herfra; en
        pris, UBS har svaret på, kommer først. Klik på en post for grundlaget og alle kilder.
      </p>
      <div className={styles.ubs}>
        <h3>Priser fra UBS · har forrang for kataloget</h3>
        {answers.length === 0 ? (
          <p className={styles.summary}>Ingen besvarede spørgsmål om priser endnu.</p>
        ) : (
          <ul>
            {answers.map((a) => (
              <li key={a.id}>
                <span className="mono">{a.id}</span> {a.question} <span className={styles.faint}>→</span> {a.answer}
                <span className={styles.sub}>
                  {named.has(a.id)
                    ? `Gælder ${categories
                        .filter((c) => c.ubs_answers.includes(a.id))
                        .map(priceCategoryLabel)
                        .join(", ")}`
                    : "Nævner ingen udstyrskategori: gælder ikke kataloget her"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {rows.length > 0 && (
        <Table
          label="Priskatalog"
          columns={columns}
          rows={shown}
          rowKey={(x) => x.key}
          sort={sort}
          onSort={(key) => setSort(nextSort(sort, key, key === "value" ? "desc" : "asc"))}
          selected={null}
          onRow={(x) => setOpen(open === x.key ? null : x.key)}
          open={open}
          renderOpen={(x) => (
            <div className={styles.detail} lang="en">
              {x.item.basis && <p>{x.item.basis}</p>}
              {x.item.sources && x.item.sources.length > 0 && (
                <ul>
                  {x.item.sources.map((s) => (
                    <li key={s.url}>
                      <a href={s.url} target="_blank" rel="noreferrer noopener">
                        {host(s.url)}
                      </a>
                      {s.gives && <span className={styles.sub}>{s.gives}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        />
      )}
      {reg.catalog.benchmarks.length > 0 && (
        <>
          <div className={styles.sectionHead}>
            <h2>Hele anlæg til sammenligning</h2>
            <p>Hvad hele frøanlæg har kostet: en størrelsesorden for budgettet, ikke en pris pr. linje.</p>
          </div>
          <div className={styles.benches}>
            {reg.catalog.benchmarks.map((b) => (
              <article key={b.id} className={styles.bench}>
                <h3>{b.name}</h3>
                <span className={styles.benchValue}>
                  {eur(b.value)} <span className={styles.faint}>{b.unit === "EUR in total" ? "EUR i alt" : b.unit}</span>
                </span>
                {b.period && <span className="mono">{b.period}</span>}
                {b.covers && (
                  <p lang="en">
                    <span className="label">Dækker </span>
                    {b.covers}
                  </p>
                )}
                {b.note && (
                  <p lang="en">
                    <span className="label">Note </span>
                    {b.note}
                  </p>
                )}
                {(b.sources ?? []).map((s) => (
                  <a key={s.url} href={s.url} target="_blank" rel="noreferrer noopener" title={s.gives}>
                    {host(s.url)}
                  </a>
                ))}
              </article>
            ))}
          </div>
        </>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ the tab

export default function ResearchTab({
  manifest,
  query,
  reg,
  log,
}: RegisterProps & { reg: RegistersFile; log: DecisionLogFile | null }) {
  const runId = manifest.run_id;
  const [filter, setFilter] = useState<ResearchFilter>({
    agent: query.agent ?? "",
    stage: query.stage ?? "",
    status: query.status ?? "",
    used: query.used ?? "",
    q: query.q ?? "",
  });
  const [sort, setSort] = useState<Sort>({ key: query.sort ?? "round", dir: query.dir === "asc" ? "asc" : "desc" });
  const [selected, setSelected] = useState<string | null>(query.sel ?? null);
  useAddress({
    tab: "research",
    agent: filter.agent || null,
    stage: filter.stage || null,
    status: filter.status || null,
    used: filter.used || null,
    q: filter.q.trim() || null,
    sort: sort.key === "round" ? null : sort.key,
    dir: sort.dir === "desc" ? null : sort.dir,
    sel: selected,
  });

  const all = useMemo(() => researchViews(log, reg, manifest), [log, reg, manifest]);
  const columns: Column<ResearchView>[] = [
    {
      key: "round",
      label: "Runde",
      sort: (v) => v.round * 100 + Number(v.entry.task_id.replace(/\D/g, "") || 0),
      render: (v) => <span className={styles.id}>{r(v.round)}</span>,
    },
    {
      key: "task",
      label: "Opgave",
      className: styles.wide,
      sort: (v) => v.entry.what.translated ?? v.entry.what.original,
      render: (v) => (
        <>
          <span className={styles.clamp}>
            <span className={`${styles.mono} ${styles.faint}`}>{v.entry.task_id} </span>
            <T t={v.entry.what} language="da" />
          </span>
          {v.entry.for_order && <span className={`${styles.sub} ${styles.mono}`}>til {v.entry.for_order}</span>}
        </>
      ),
    },
    {
      key: "agent",
      label: "Agent",
      sort: (v) => v.entry.agent,
      render: (v) => (
        <>
          <span className={styles.id}>{v.entry.agent}</span>
          <span className={styles.sub}>{agentLabel(v.entry.agent) ?? ""}</span>
        </>
      ),
    },
    {
      key: "stage",
      label: "Trin",
      sort: (v) => rank(STAGE_ORDER, v.stage) ?? (v.stage ? 50 : null),
      render: (v) => (v.stage ? <span className={styles.nowrap}>{stageLabel(v.stage)}</span> : <span className={styles.faint}>–</span>),
    },
    {
      key: "status",
      label: "Status",
      sort: (v) => rank(STATUS_ORDER, v.entry.status),
      render: (v) => <span className={styles.nowrap}>{RESEARCH_STATUS[v.entry.status] ?? v.entry.status}</span>,
    },
    {
      key: "queries",
      label: "Søgninger",
      align: "right",
      sort: (v) => v.entry.queries.length,
      render: (v) => <span className={styles.num}>{v.entry.queries.length}</span>,
    },
    {
      key: "sources",
      label: "Kilder",
      align: "right",
      sort: (v) => v.entry.sources.length,
      render: (v) => <span className={styles.num}>{v.entry.sources.length}</span>,
    },
    {
      key: "used",
      label: "Brugt",
      title: "Citerer en beslutning i samme eller en senere runde en af opgavens kilder?",
      sort: (v) => (v.used.length ? v.used[0]!.round : null),
      render: (v) =>
        v.used.length ? (
          <span className={styles.nowrap}>
            ja <span className={`${styles.mono} ${styles.faint}`}>· {r(v.used[0]!.round)}</span>
            {v.used.length > 1 && <span className={styles.sub}>{v.used.length} beslutninger</span>}
          </span>
        ) : (
          <span className={styles.faint}>nej</span>
        ),
    },
    {
      key: "link",
      label: "",
      render: (v) => (
        <span className={styles.nowrap}>
          {v.used[0] && (
            <Link
              className={styles.link}
              href={hrefLog(runId, { focus: v.used[0].key, round: v.used[0].round })}
              title="Åbn beslutningen i feedet"
            >
              log
              <ArrowRight size={11} strokeWidth={1.5} />
            </Link>
          )}{" "}
          <ChevronDown className={styles.chevron} size={13} strokeWidth={1.25} />
        </span>
      ),
    },
  ];

  const shown = useMemo(() => {
    const kept = all.filter((v) => researchViewMatches(v, filter));
    const col = columns.find((c) => c.key === sort.key) ?? columns[0]!;
    return sortRows(kept, col.sort ?? (() => null), sort.dir);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- columns only render
  }, [all, filter, sort]);

  const options = useMemo(() => {
    const agents = [...new Set(all.map((v) => v.entry.agent).filter(Boolean))].sort();
    const stages = new Set(all.map((v) => v.stage).filter((s): s is string => Boolean(s)));
    for (const p of reg.catalog.pages) p.products.forEach((x) => x.stages.forEach((s) => stages.add(s)));
    const statuses = [...new Set(all.map((v) => v.entry.status))].sort((a, b) => (rank(STATUS_ORDER, a) ?? 9) - (rank(STATUS_ORDER, b) ?? 9));
    return {
      agents,
      statuses,
      stages: [...stages].sort((a, b) => (rank(STAGE_ORDER, a) ?? 50) - (rank(STAGE_ORDER, b) ?? 50) || a.localeCompare(b)),
    };
  }, [all, reg]);
  const set = (key: keyof ResearchFilter) => (e: { target: { value: string } }) => setFilter({ ...filter, [key]: e.target.value });
  const filtered = Boolean(filter.agent || filter.stage || filter.status || filter.used || filter.q.trim());
  const usedCount = shown.filter((v) => v.used.length).length;

  return (
    <>
      <div className={styles.bar} role="search" aria-label="Filtre for research">
        <label className={styles.field}>
          <span className="label">Søg</span>
          <input type="search" value={filter.q} onChange={set("q")} placeholder="pillering, Cimbria, transformer …" />
        </label>
        <label className={styles.field}>
          <span className="label">Agent</span>
          <select value={filter.agent} onChange={set("agent")}>
            <option value="">Alle</option>
            {options.agents.map((a) => (
              <option key={a} value={a}>
                {agentLabel(a) ? `${a} · ${agentLabel(a)}` : a}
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
        <label className={styles.field}>
          <span className="label">Status</span>
          <select value={filter.status} onChange={set("status")}>
            <option value="">Alle</option>
            {options.statuses.map((s) => (
              <option key={s} value={s}>
                {RESEARCH_STATUS[s] ?? s}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.field}>
          <span className="label">Brugt i en beslutning</span>
          <select value={filter.used} onChange={set("used")}>
            <option value="">Alle</option>
            <option value="yes">Ja</option>
            <option value="no">Nej</option>
          </select>
        </label>
        {filtered && (
          <button className={styles.reset} onClick={() => setFilter(NO_RESEARCH_FILTER)}>
            Nulstil
          </button>
        )}
        <span className={styles.count}>
          {shown.length} {shown.length === 1 ? "opgave" : "opgaver"} · {usedCount} brugt
        </span>
      </div>

      {all.length === 0 ? (
        <p className={styles.empty}>Kørslen har ingen research-opgaver i beslutningsloggen.</p>
      ) : (
        <Table
          label="Research-opgaver"
          columns={columns}
          rows={shown}
          rowKey={(v) => v.key}
          sort={sort}
          onSort={(key) => setSort(nextSort(sort, key, ["round", "queries", "sources"].includes(key) ? "desc" : "asc"))}
          selected={selected}
          onRow={(v) => {
            const next = selected === v.key ? null : v.key;
            setSelected(next);
            if (next) markInAddress("sel", next);
          }}
          open={selected}
          renderOpen={(v) => <TaskDetail v={v} runId={runId} />}
        />
      )}
      <p className={styles.summary}>
        «Brugt» betyder, at en godkendt beslutning i samme eller en senere runde citerer en af opgavens kilder i sine tal.
      </p>

      <Catalog reg={reg} runId={runId} q={filter.q} stage={filter.stage} />
      <Prices reg={reg} query={query} />
    </>
  );
}
