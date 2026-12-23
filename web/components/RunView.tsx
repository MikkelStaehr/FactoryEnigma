"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

import { fetchRound, loadRounds } from "@/lib/data";
import { MONTHS, zoneName } from "@/lib/labels";
import { layoutFor, type SceneLayout } from "@/lib/layout";
import { type Tone, TONE_COLOR, TONE_LABEL } from "@/lib/lines";
import {
  type CameraView,
  createViewStore,
  useView,
  ViewContext,
  type ViewStore,
} from "@/lib/store";
import { stepRound } from "@/lib/timeline";
import type { Manifest } from "@/lib/types";

import LogDrawer from "./panel/LogDrawer";
import Panel from "./panel/Panel";
import styles from "./RunView.module.css";
import { LabelLayer } from "./scene/Labels";
import Timeline from "./timeline/Timeline";
import ViewTabs from "./ViewTabs";

const Scene = dynamic(() => import("./scene/Scene"), { ssr: false });

const PLAY_MS = 1800;
const LEGEND: Tone[] = ["line1", "line2", "legacy", "neutral"];

export default function RunView({
  manifest,
  initialRound,
  initialSelected,
  initialView = "hall",
}: {
  manifest: Manifest;
  initialRound: number;
  initialSelected: string | null;
  initialView?: CameraView;
}) {
  // One store per view, starting at the round in the address: the server's HTML and
  // the first client render show the same round.
  const [store] = useState(() =>
    createViewStore({ round: initialRound, selectedId: initialSelected, view: initialView }),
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
  const view = useView((s) => s.view);
  const selectedId = useView((s) => s.selectedId);

  // Load the asked round first, then the others in the background.
  useEffect(() => {
    const { round: first, putRound } = store.getState();
    loadRounds(manifest.run_id, manifest.rounds, first, putRound).catch((err) =>
      console.error(err),
    );
  }, [manifest, store]);

  // A round asked for before the background loading reaches it is fetched at once.
  useEffect(() => {
    if (loaded) return;
    fetchRound(manifest.run_id, round)
      .then((data) => store.getState().putRound(data))
      .catch((err) => console.error(err));
  }, [manifest.run_id, round, loaded, store]);

  const layout = useMemo(() => layoutFor(manifest), [manifest]);

  // Keep the round, the selection and the framed view in the address (so a view can be
  // shared and reloaded); only when they differ, and keeping the router's history state.
  useEffect(() => {
    const url = new URL(window.location.href);
    const want: Record<string, string | null> = {
      round: String(round),
      select: selectedId,
      view: view === "plot" ? "plot" : null,
    };
    if (Object.entries(want).every(([k, v]) => url.searchParams.get(k) === v)) return;
    for (const [k, v] of Object.entries(want)) {
      if (v === null) url.searchParams.delete(k);
      else url.searchParams.set(k, v);
    }
    window.history.replaceState(window.history.state, "", url);
  }, [round, selectedId, view]);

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
        // The log first, then the zone zoom, then the selection.
        if (s.logOpen) s.setLogOpen(false);
        else if (!s.zoomBack()) s.select(null);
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
        <ViewTabs runId={manifest.run_id} current="3d" round={round} />
        <span className={styles.runId}>{manifest.run_id}</span>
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
      <ViewSwitch layout={layout} />
      <Panel manifest={manifest} />
      <Timeline manifest={manifest} />
      <LogDrawer />
    </div>
  );
}

const VIEWS: [CameraView, string][] = [
  ["hall", "Hal"],
  ["plot", "Hele grunden"],
];

/** The framed view (the hall or the whole plot), and the zone zoomed into, if any. */
function ViewSwitch({ layout }: { layout: SceneLayout }) {
  const view = useView((s) => s.view);
  const zoneId = useView((s) => s.zoneId);
  const setView = useView((s) => s.setView);
  const zoomBack = useView((s) => s.zoomBack);
  const zone = layout.zones.find((z) => z.element.id === zoneId);
  return (
    <div className={styles.views}>
      <div className={styles.viewButtons} role="group" aria-label="Udsnit">
        {VIEWS.map(([v, label]) => (
          <button
            key={v}
            aria-pressed={!zone && view === v}
            onClick={() => setView(v)}
            title={v === "hall" ? "Bygningerne med maskinerne" : "Hele grunden med gården"}
          >
            {label}
          </button>
        ))}
      </div>
      {zone ? (
        <button className={styles.zoneBack} onClick={() => zoomBack()} title="Tilbage (Esc)">
          <span>{zoneName(zone.element, layout.zones.map((z) => z.element))}</span>
          <kbd className="mono">Esc</kbd>
        </button>
      ) : (
        <span className={styles.hint}>Dobbeltklik på en zone for at zoome ind</span>
      )}
    </div>
  );
}

function capital(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
