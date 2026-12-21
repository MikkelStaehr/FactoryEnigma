"use client";

import { useEffect, useMemo, useState } from "react";

import {
  ACTION_LABEL,
  agentLabel,
  buildIndex,
  type DecisionLogFile,
  filterOptions,
  isFiltered,
  KIND_LABEL,
  type LogFilter,
  matches,
  NO_FILTER,
  researchMatches,
  roundItems,
  type RoundLog,
  stageLabel,
} from "@/lib/decisions";
import { MONTHS, num } from "@/lib/labels";
import { useDecisionLog } from "@/lib/useDecisionLog";
import type { Manifest } from "@/lib/types";

import ViewTabs from "../ViewTabs";
import { Card, type CardContext } from "./Cards";
import styles from "./log.module.css";
import ResearchFold from "./ResearchFold";

export type Order = "newest" | "oldest";

declare global {
  interface Window {
    __ubsLogReady?: boolean;
  }
}

function capital(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function Summary({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <p className={styles.summary} data-clamp={!open || undefined}>
        {text}
      </p>
      {text.length > 220 && (
        <button className={styles.more} onClick={() => setOpen(!open)}>
          {open ? "Vis mindre" : "Vis hele"}
        </button>
      )}
    </>
  );
}

function RoundGroup({
  log,
  manifest,
  filter,
  ctx,
}: {
  log: RoundLog;
  manifest: Manifest;
  filter: LogFilter;
  ctx: CardContext;
}) {
  const items = roundItems(log).filter((item) => matches(item, filter, ctx.index, manifest));
  const research = log.research.some((r) => researchMatches(r, filter));
  const filtered = isFiltered(filter);
  if (filtered && !items.length && !research) return null;
  const cal = manifest.calendar.find((c) => c.round === log.round);
  const build = manifest.build_windows.some((w) => w.first_round <= log.round && log.round <= w.last_round);
  const context = cal?.campaign ? `kampagne ${cal.campaign}` : build ? "byggevindue" : null;
  const meta = [
    log.mode === "full" ? "fuld runde" : log.mode === "light" ? "let runde" : null,
    log.cost_usd !== null ? `$${num(log.cost_usd, 2)}` : null,
    context,
  ].filter(Boolean);
  return (
    <section id={`round-${log.round}`} className={styles.round}>
      <header className={styles.roundHead}>
        <span className={styles.roundNo}>Runde {log.round}</span>
        <span className={styles.roundTitle}>
          {cal ? `${capital(MONTHS[cal.month - 1] ?? "")} år ${cal.year}` : `Runde ${log.round}`}
        </span>
        <span className={styles.roundMeta}>{meta.join(" · ")}</span>
      </header>
      {!filtered && log.summary && <Summary text={log.summary} />}
      {items.map((item) => (
        <Card key={item.key} item={item} ctx={ctx} />
      ))}
      <ResearchFold log={log} filter={filter} ctx={ctx} />
    </section>
  );
}

function Filters({
  file,
  filter,
  setFilter,
  shown,
  ctx,
}: {
  file: DecisionLogFile;
  filter: LogFilter;
  setFilter: (f: LogFilter) => void;
  shown: number;
  ctx: CardContext;
}) {
  const options = useMemo(() => filterOptions(file, ctx.index), [file, ctx.index]);
  const set = (key: keyof LogFilter) => (e: { target: { value: string } }) =>
    setFilter({ ...filter, [key]: e.target.value });
  return (
    <aside className={styles.filters} aria-label="Filtre">
      <label className={styles.field}>
        <span className="label">Søg</span>
        <input
          type="search"
          value={filter.q}
          onChange={set("q")}
          placeholder="M-PEL-1, pillering, reserve …"
        />
      </label>
      <label className={styles.field}>
        <span className="label">Type</span>
        <select value={filter.type} onChange={set("type")}>
          <option value="">Alle</option>
          <optgroup label="Kort">
            {options.kinds.map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </optgroup>
          <optgroup label="Beslutningstype">
            {options.actions.map((a) => (
              <option key={a} value={`action:${a}`}>
                {ACTION_LABEL[a] ?? a}
              </option>
            ))}
          </optgroup>
        </select>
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
      <span className={styles.count}>
        {shown} {shown === 1 ? "kort" : "kort"} i {file.rounds.length} runder
      </span>
      {isFiltered(filter) && (
        <button className={styles.reset} onClick={() => setFilter(NO_FILTER)}>
          Nulstil filtre
        </button>
      )}
    </aside>
  );
}

export default function LogView({
  manifest,
  initialFilter,
  initialOrder,
  focus,
  round,
}: {
  manifest: Manifest;
  initialFilter: LogFilter;
  initialOrder: Order;
  focus: string | null;
  round: number | null;
}) {
  const state = useDecisionLog(manifest.run_id);
  const [filter, setFilter] = useState<LogFilter>(initialFilter);
  const [order, setOrder] = useState<Order>(initialOrder);
  const file = state.status === "ready" ? state.file : null;
  const index = useMemo(() => buildIndex(file, manifest), [file, manifest]);
  const language = file?.rounds[0]?.language ?? "da";
  const ctx: CardContext = { runId: manifest.run_id, manifest, index, language, focus };

  // Keep the filters and the order in the address (a filtered view can be shared).
  useEffect(() => {
    const url = new URL(window.location.href);
    const want: Record<string, string | null> = {
      type: filter.type || null,
      agent: filter.agent || null,
      stage: filter.stage || null,
      q: filter.q.trim() || null,
      order: order === "oldest" ? "oldest" : null,
    };
    if (Object.entries(want).every(([k, v]) => url.searchParams.get(k) === v)) return;
    for (const [k, v] of Object.entries(want)) {
      if (v === null) url.searchParams.delete(k);
      else url.searchParams.set(k, v);
    }
    window.history.replaceState(window.history.state, "", url);
  }, [filter, order]);

  // Scroll to the card (or the round) the address points at, once the log is drawn.
  useEffect(() => {
    if (!file) return;
    const target = focus ? document.getElementById(focus) : round ? document.getElementById(`round-${round}`) : null;
    target?.scrollIntoView({ block: focus ? "center" : "start" });
    window.__ubsLogReady = true;
    document.documentElement.dataset.ready = "log";
  }, [file, focus, round]);

  const rounds = useMemo(() => {
    const list = [...(file?.rounds ?? [])];
    return order === "newest" ? list.reverse() : list;
  }, [file, order]);

  const shown = useMemo(
    () =>
      (file?.rounds ?? []).reduce(
        (n, log) => n + roundItems(log).filter((i) => matches(i, filter, index, manifest)).length,
        0,
      ),
    [file, filter, index, manifest],
  );

  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={styles.topInner}>
          <ViewTabs runId={manifest.run_id} current="log" round={round ?? manifest.rounds[0]} />
          <div className={styles.heading}>
            <span className="label">{manifest.run_id}</span>
            <h1>Beslutningslog</h1>
          </div>
          <div className={styles.order} role="group" aria-label="Rækkefølge">
            <button aria-pressed={order === "newest"} onClick={() => setOrder("newest")}>
              Nyeste først
            </button>
            <button aria-pressed={order === "oldest"} onClick={() => setOrder("oldest")}>
              Kronologisk
            </button>
          </div>
        </div>
      </header>
      <div className={styles.layout}>
        {file ? (
          <>
            <Filters file={file} filter={filter} setFilter={setFilter} shown={shown} ctx={ctx} />
            <main className={styles.feed}>
              {rounds.map((log) => (
                <RoundGroup key={log.round} log={log} manifest={manifest} filter={filter} ctx={ctx} />
              ))}
              {isFiltered(filter) && shown === 0 && !rounds.some((l) => l.research.some((r) => researchMatches(r, filter))) && (
                <p className={styles.empty}>Ingen kort passer til filtrene.</p>
              )}
            </main>
          </>
        ) : (
          <>
            <span />
            <main className={styles.feed}>
              {state.status === "loading" && <p className={styles.empty}>Indlæser beslutningsloggen …</p>}
              {state.status === "error" && <p className={styles.empty}>Loggen kunne ikke hentes: {state.message}</p>}
              {state.status === "missing" && (
                <p className={styles.empty}>
                  Kørslen er eksporteret uden beslutningslog. Byg den og eksportér igen:
                  <br />
                  <code>uv run --project agents ubs-agents backfill-decision-log {manifest.run_id}</code>
                  <br />
                  <code>uv run --project sim ubs-sim export-web {manifest.run_id}</code>
                </p>
              )}
            </main>
          </>
        )}
      </div>
    </div>
  );
}
