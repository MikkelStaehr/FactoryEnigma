"use client";

import { ChevronDown } from "lucide-react";
import { useState } from "react";

import {
  CONFIDENCE,
  figureName,
  type EstimateEntry,
  type LogFilter,
  RESEARCH_STATUS,
  type ResearchEntry,
  researchMatches,
  type RoundLog,
  type SourceEntry,
} from "@/lib/decisions";
import { num } from "@/lib/labels";

import { type CardContext, T } from "./Cards";
import styles from "./log.module.css";

function host(url: string): string {
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function value(v: number, unit: string | null): string {
  const digits = Math.abs(v) >= 100 ? 0 : 2;
  return unit ? `${num(v, digits)} ${unit}` : num(v, digits);
}

function Task({ r, language }: { r: ResearchEntry; language: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={styles.row}>
      <button className={styles.rowHead} aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={styles.rowId}>{r.task_id}</span>
        <span className={styles.rowText}>
          <span className="mono muted">{r.agent}</span> <T t={r.what} language={language} />
        </span>
        <span className={styles.status} data-status={r.status}>
          {RESEARCH_STATUS[r.status] ?? r.status}
        </span>
        <ChevronDown size={13} strokeWidth={1.25} />
      </button>
      {open && (
        <div className={styles.rowBody}>
          <p>
            <span className="label">Hvorfor </span>
            <T t={r.why} language={language} />
          </p>
          {r.result.original && (
            <p>
              <span className="label">Resultat </span>
              <T t={r.result} language={language} />
            </p>
          )}
          {r.queries.length > 0 && (
            <p className={styles.queries}>søgt: {r.queries.map((q) => `«${q}»`).join(" · ")}</p>
          )}
          {r.sources.length > 0 && (
            <ul className={styles.sourceList}>
              {r.sources.map((s) => (
                <li key={s.url}>
                  <a href={s.url} target="_blank" rel="noreferrer noopener">
                    {s.title ?? host(s.url)}
                  </a>
                  <span className={styles.sub}>{host(s.url)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

interface FigureLine {
  key: string;
  name: string;
  value: number;
  unit: string | null;
  estimate: EstimateEntry | null;
  source: { url: string; title: string | null } | null;
  agent: string;
}

function figureLines(log: RoundLog): FigureLine[] {
  const lines: FigureLine[] = log.estimates.map((e, i) => ({
    key: `e${i}`,
    name: e.name,
    value: e.value,
    unit: e.unit,
    estimate: e,
    source: null,
    agent: e.agent,
  }));
  for (const s of log.sources) {
    s.uses.forEach((u, i) => {
      if (u.value === null) return;
      lines.push({
        key: `${s.url}-${i}`,
        name: u.used_for,
        value: u.value,
        unit: u.unit,
        estimate: null,
        source: { url: s.url, title: s.title },
        agent: u.agent,
      });
    });
  }
  return lines;
}

/** A number with its provenance: a source (link) or an estimate with its confidence. */
function FigureItem({ f, language }: { f: FigureLine; language: string }) {
  const [open, setOpen] = useState(false);
  const e = f.estimate;
  const name = figureName(f.name);
  return (
    <>
      <button className={styles.figureHead} aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={styles.figureName} lang={name.translated ? undefined : "en"} title={f.name}>
          {name.label}
        </span>
        <span className={styles.figureValue}>{value(f.value, f.unit ?? name.unit ?? null)}</span>
        <span className={styles.figureKind}>
          {e ? `est. · ${e.confidence ? CONFIDENCE[e.confidence] : "–"}` : "kilde"}
        </span>
        <ChevronDown size={13} strokeWidth={1.25} />
      </button>
      {open && (
        <div className={styles.provenance}>
          {e ? (
            <>
              <p>
                <T t={e.rationale} language={language} />
              </p>
              <p className="mono">
                {e.confidence && `sikkerhed ${CONFIDENCE[e.confidence]}`}
                {e.confidence && e.interval && " · "}
                {e.interval && `interval ${value(e.interval[0], null)}–${value(e.interval[1], f.unit)}`}
                {` · ${f.agent}`}
              </p>
            </>
          ) : (
            f.source && (
              <p>
                <a href={f.source.url} target="_blank" rel="noreferrer noopener">
                  {f.source.title ?? host(f.source.url)}
                </a>
                <span className="mono muted"> · {f.agent}</span>
              </p>
            )
          )}
        </div>
      )}
    </>
  );
}

function Sources({ sources }: { sources: SourceEntry[] }) {
  return (
    <ul className={styles.sourceList}>
      <Limited
        items={sources}
        noun="kilder"
        render={(s) => (
        <li key={s.url}>
          <a href={s.url} target="_blank" rel="noreferrer noopener">
            {s.title ?? host(s.url)}
          </a>
          <span className={styles.sub}>
            {host(s.url)} · brugt til {s.uses.map((u) => figureName(u.used_for).label).join(", ")}
          </span>
        </li>
        )}
      />
    </ul>
  );
}

const FIRST = 8;

/** The first few of a long list, and a button for the rest. */
function Limited<T>({ items, render, noun }: { items: T[]; render: (item: T) => React.ReactNode; noun: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, FIRST);
  return (
    <>
      {shown.map(render)}
      {items.length > FIRST && (
        <button className={styles.showAll} onClick={() => setAll(!all)}>
          {all ? "Vis færre" : `Vis alle ${items.length} ${noun}`}
        </button>
      )}
    </>
  );
}

/** The round's research, numbers, sources and questions for UBS, folded. */
export default function ResearchFold({
  log,
  filter,
  ctx,
}: {
  log: RoundLog;
  filter: LogFilter;
  ctx: CardContext;
}) {
  const [open, setOpen] = useState(filter.type === "research");
  const tasks = log.research.filter((r) => researchMatches(r, filter));
  const showAll = !filter.type || filter.type === "research";
  const filtered = Boolean(filter.agent || filter.stage || filter.q.trim());
  const figures = showAll && !filtered ? figureLines(log) : [];
  const sources = showAll && !filtered ? log.sources : [];
  const ubs = showAll && !filtered ? log.ubs_questions : [];
  if (!tasks.length && !figures.length && !sources.length && !ubs.length) return null;
  const counts = [
    tasks.length ? `${tasks.length} ${tasks.length === 1 ? "opgave" : "opgaver"}` : null,
    figures.length ? `${figures.length} tal` : null,
    sources.length ? `${sources.length} ${sources.length === 1 ? "kilde" : "kilder"}` : null,
    ubs.length ? `${ubs.length} spørgsmål til UBS` : null,
  ].filter(Boolean);
  return (
    <section className={styles.research}>
      <button className={styles.researchToggle} aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>Research og kilder</span>
        <span className="mono">{counts.join(" · ")}</span>
        <ChevronDown size={14} strokeWidth={1.25} />
      </button>
      {open && (
        <div className={styles.researchBody}>
          {tasks.length > 0 && (
            <div>
              <h4>Opgaver</h4>
              <div className={styles.rows}>
                {tasks.map((r) => (
                  <Task key={r.task_id} r={r} language={ctx.language} />
                ))}
              </div>
            </div>
          )}
          {figures.length > 0 && (
            <div>
              <h4>Tal</h4>
              <div className={styles.figures}>
                <Limited
                  items={figures}
                  noun="tal"
                  render={(f) => <FigureItem key={f.key} f={f} language={ctx.language} />}
                />
              </div>
            </div>
          )}
          {sources.length > 0 && (
            <div>
              <h4>Kilder</h4>
              <Sources sources={sources} />
            </div>
          )}
          {ubs.length > 0 && (
            <div>
              <h4>Spørgsmål til UBS</h4>
              <ul className={styles.sourceList}>
                {ubs.map((q, i) => (
                  <li key={q.id ?? i}>
                    {q.id && (
                      <span className={`mono ${styles.sub}`}>
                        {q.id}
                        {q.new ? " · ny" : ""}
                      </span>
                    )}
                    <T t={q.question} language={ctx.language} />
                    <span className={styles.sub}>
                      Estimat imens: <T t={q.estimate} language={ctx.language} />
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
