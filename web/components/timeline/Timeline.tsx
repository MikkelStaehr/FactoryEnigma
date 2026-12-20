"use client";

import { ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import { useMemo } from "react";

import { MONTHS } from "@/lib/labels";
import { useView } from "@/lib/store";
import { stepRound, timelineBands, timelineCells } from "@/lib/timeline";
import type { Manifest } from "@/lib/types";

import styles from "./timeline.module.css";

export default function Timeline({ manifest }: { manifest: Manifest }) {
  const round = useView((s) => s.round);
  const playing = useView((s) => s.playing);
  const setRound = useView((s) => s.setRound);
  const setPlaying = useView((s) => s.setPlaying);
  const cells = useMemo(() => timelineCells(manifest), [manifest]);
  const bands = useMemo(() => timelineBands(manifest), [manifest]);
  const total = manifest.total_rounds;
  const pct = (r: number) => `${((r - 1) / total) * 100}%`;
  const width = (first: number, last: number) => `${((last - first + 1) / total) * 100}%`;
  const deadline = manifest.legacy_removal_deadline_round;

  return (
    <div className={styles.bar}>
      <div className={styles.controls}>
        <button
          onClick={() => setRound(stepRound(manifest, round, -1))}
          aria-label="Forrige runde"
          className={styles.icon}
        >
          <ChevronLeft size={17} strokeWidth={1.25} />
        </button>
        <button
          onClick={() => setPlaying(!playing)}
          aria-label={playing ? "Pause" : "Afspil"}
          className={styles.play}
        >
          {playing ? <Pause size={15} strokeWidth={1.25} /> : <Play size={15} strokeWidth={1.25} />}
        </button>
        <button
          onClick={() => setRound(stepRound(manifest, round, 1))}
          aria-label="Næste runde"
          className={styles.icon}
        >
          <ChevronRight size={17} strokeWidth={1.25} />
        </button>
        <span className={styles.roundNo}>
          <span className="mono">{String(round).padStart(2, "0")}</span>
          <span className={styles.of}>/{total}</span>
        </span>
      </div>

      <div className={styles.track}>
        <div className={styles.bands}>
          {bands.map((b) => (
            <div
              key={`${b.kind}${b.first}`}
              className={styles.band}
              data-kind={b.kind}
              style={{ left: pct(b.first), width: width(b.first, b.last) }}
              title={`${b.label}: runde ${b.first}–${b.last}`}
            >
              <span>{b.label}</span>
            </div>
          ))}
          <div className={styles.deadline} style={{ left: `calc(${pct(deadline)} + ${100 / total / 2}%)` }}>
            <span>Legacy-frist</span>
          </div>
        </div>
        <div className={styles.cells} role="slider" aria-valuemin={1} aria-valuemax={total} aria-valuenow={round} aria-label="Runde">
          {cells.map((c) => (
            <button
              key={c.round}
              className={styles.cell}
              data-current={c.round === round || undefined}
              data-data={c.hasData || undefined}
              data-campaign={c.campaign !== null || undefined}
              disabled={!c.hasData}
              onClick={() => setRound(c.round)}
              title={`Runde ${c.round} · ${MONTHS[c.month - 1]} år ${c.year}${c.hasData ? "" : " · ikke spillet"}`}
            >
              <span className={styles.tick} />
              <span className={styles.letter}>{c.letter}</span>
            </button>
          ))}
        </div>
        <div className={styles.years}>
          {cells
            .filter((c) => c.month === 1)
            .map((c) => (
              <span key={c.year} style={{ left: pct(c.round) }}>
                År {c.year}
              </span>
            ))}
        </div>
      </div>
    </div>
  );
}
