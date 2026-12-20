"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

import { loadRounds } from "@/lib/data";
import { MONTHS } from "@/lib/labels";
import { computeLayout } from "@/lib/layout";
import { useView } from "@/lib/store";
import { stepRound } from "@/lib/timeline";
import type { Manifest } from "@/lib/types";

import LogDrawer from "./panel/LogDrawer";
import Panel from "./panel/Panel";
import { LabelLayer } from "./scene/Labels";
import styles from "./RunView.module.css";
import Timeline from "./timeline/Timeline";

const Scene = dynamic(() => import("./scene/Scene"), { ssr: false });

const PLAY_MS = 1800;

export default function RunView({
  manifest,
  initialRound,
  initialSelected,
}: {
  manifest: Manifest;
  initialRound: number;
  initialSelected: string | null;
}) {
  // Set the first round before anything reads the store; load the rounds in the
  // background (the first one first).
  useState(() => {
    useView.setState({ round: initialRound, selectedId: initialSelected, rounds: {} });
    return true;
  });
  const round = useView((s) => s.round);
  const playing = useView((s) => s.playing);
  const data = useView((s) => s.rounds[s.round]);
  useEffect(() => {
    const put = useView.getState().putRound;
    loadRounds(manifest.run_id, manifest.rounds, initialRound, put).catch((err) =>
      console.error(err),
    );
  }, [manifest, initialRound]);

  const layout = useMemo(() => computeLayout(manifest), [manifest]);

  // Keep the round in the address, so a view can be shared and reloaded.
  useEffect(() => {
    const url = new URL(window.location.href);
    url.searchParams.set("round", String(round));
    window.history.replaceState(null, "", url);
  }, [round]);

  // Playback: step through the exported rounds.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      const { round: r, setRound, setPlaying } = useView.getState();
      const next = stepRound(manifest, r, 1);
      if (next === r) setPlaying(false);
      else setRound(next);
    }, PLAY_MS);
    return () => window.clearInterval(timer);
  }, [playing, manifest]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      const s = useView.getState();
      if (e.key === "ArrowRight") s.setRound(stepRound(manifest, s.round, 1));
      else if (e.key === "ArrowLeft") s.setRound(stepRound(manifest, s.round, -1));
      else if (e.key === " ") {
        e.preventDefault();
        s.setPlaying(!s.playing);
      } else if (e.key === "Escape") {
        if (s.logOpen) s.setLogOpen(false);
        else s.select(null);
      } else return;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [manifest]);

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
        {!data && <span className={styles.loading}>indlæser runde {round} …</span>}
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
