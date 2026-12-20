"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

import { loadRounds } from "@/lib/data";
import { MONTHS } from "@/lib/labels";
import { computeLayout } from "@/lib/layout";
import { type Tone, TONE_COLOR, TONE_LABEL } from "@/lib/lines";
import { createViewStore, useView, ViewContext, type ViewStore } from "@/lib/store";
import { stepRound } from "@/lib/timeline";
import type { Manifest } from "@/lib/types";

import LogDrawer from "./panel/LogDrawer";
import Panel from "./panel/Panel";
import styles from "./RunView.module.css";
import { LabelLayer } from "./scene/Labels";
import Timeline from "./timeline/Timeline";

const Scene = dynamic(() => import("./scene/Scene"), { ssr: false });

const PLAY_MS = 1800;
const LEGEND: Tone[] = ["line1", "line2", "legacy", "neutral"];

export default function RunView({
  manifest,
  initialRound,
  initialSelected,
}: {
  manifest: Manifest;
  initialRound: number;
  initialSelected: string | null;
}) {
  // One store per view, starting at the round in the address: the server's HTML and
  // the first client render show the same round.
  const [store] = useState(() =>
    createViewStore({ round: initialRound, selectedId: initialSelected }),
  );
  return (
    <ViewContext.Provider value={store}>
      <RunViewInner manifest={manifest} store={store} />
    </ViewContext.Provider>
  );
}

function RunViewInner({ manifest, store }: { manifest: Manifest; store: ViewStore }) {
  const round = useView((s) => s.round);
  const playing = useView((s) => s.playing);
  const loaded = useView((s) => Boolean(s.rounds[s.round]));

  // Load the asked round first, then the others in the background.
  useEffect(() => {
    const { round: first, putRound } = store.getState();
    loadRounds(manifest.run_id, manifest.rounds, first, putRound).catch((err) =>
      console.error(err),
    );
  }, [manifest, store]);

  const layout = useMemo(() => computeLayout(manifest), [manifest]);

  // Keep the round in the address (so a view can be shared and reloaded); only when it
  // differs, and keeping the router's history state.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.get("round") === String(round)) return;
    url.searchParams.set("round", String(round));
    window.history.replaceState(window.history.state, "", url);
  }, [round]);

  // Playback: step through the exported rounds.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      const { round: r, setRound, setPlaying } = store.getState();
      const next = stepRound(manifest, r, 1);
      if (next === r) setPlaying(false);
      else setRound(next);
    }, PLAY_MS);
    return () => window.clearInterval(timer);
  }, [playing, manifest, store]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      const s = store.getState();
      if (e.key === "ArrowRight") s.setRound(stepRound(manifest, s.round, 1));
      else if (e.key === "ArrowLeft") s.setRound(stepRound(manifest, s.round, -1));
      else if (e.key === " ") {
        e.preventDefault();
        s.setPlaying(!s.playing);
      } else if (e.key === "Escape") {
        if (s.logOpen) s.setLogOpen(false);
        else s.select(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [manifest, store]);

  const cal = manifest.calendar.find((c) => c.round === round);

  return (
    <div className={styles.root}>
      <div className={styles.scene}>
        <Scene manifest={manifest} layout={layout} />
        <LabelLayer manifest={manifest} layout={layout} />
      </div>
      <header className={styles.title}>
        <span className="label">{manifest.run_id}</span>
        <h1>
          {cal ? `${capital(MONTHS[cal.month - 1] ?? "")} år ${cal.year}` : `Runde ${round}`}
        </h1>
        {!loaded && <span className={styles.loading}>indlæser runde {round} …</span>}
        <ul className={styles.legend} aria-label="Farver">
          {LEGEND.map((t) => (
            <li key={t}>
              <i style={{ background: TONE_COLOR[t] }} />
              {TONE_LABEL[t]}
            </li>
          ))}
        </ul>
      </header>
      <Panel manifest={manifest} />
      <Timeline manifest={manifest} />
      <LogDrawer />
    </div>
  );
}

function capital(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
