"use client";

import { ChevronDown } from "lucide-react";
import { useState } from "react";

import { num } from "@/lib/labels";
import type { Figure } from "@/lib/types";

import styles from "./panel.module.css";

const CONFIDENCE: Record<string, string> = { low: "lav", medium: "middel", high: "høj" };

function sourceLabel(source: string): string {
  if (source.startsWith("SPEC.md#")) return source;
  try {
    const url = new URL(source);
    return url.hostname.replace(/^www\./, "") + (url.pathname.length > 1 ? url.pathname : "");
  } catch {
    return source;
  }
}

/** A number from the model with its provenance: the source, or the estimate's basis. */
export default function FigureRow({
  label,
  figure,
  unit,
  digits = 0,
  format,
}: {
  label: string;
  figure: Figure | null | undefined;
  unit?: string;
  digits?: number;
  format?: (v: number) => string;
}) {
  const [open, setOpen] = useState(false);
  if (!figure) return null;
  const value = format ? format(figure.value) : num(figure.value, digits);
  const estimate = figure.estimate !== undefined;
  return (
    <div className={styles.figure}>
      <button
        className={styles.figureHead}
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        title={estimate ? "Estimat – vis begrundelsen" : "Kilde – vis den"}
      >
        <span className={styles.figureLabel}>{label}</span>
        <span className={styles.figureValue}>
          <span className="mono">{value}</span>
          {unit && <span className={styles.unit}>{unit}</span>}
        </span>
        <span className={styles.figureKind}>{estimate ? "est." : "kilde"}</span>
        <ChevronDown
          size={13}
          strokeWidth={1.25}
          className={styles.chevron}
          data-open={open || undefined}
        />
      </button>
      {open && (
        <div className={styles.provenance}>
          {figure.source ? (
            figure.source.startsWith("http") ? (
              <a href={figure.source} target="_blank" rel="noreferrer noopener">
                {sourceLabel(figure.source)}
              </a>
            ) : (
              <span className="mono">{figure.source}</span>
            )
          ) : (
            <>
              <p>{figure.estimate}</p>
              {(figure.confidence || figure.interval) && (
                <p className="mono">
                  {figure.confidence && `sikkerhed ${CONFIDENCE[figure.confidence] ?? figure.confidence}`}
                  {figure.confidence && figure.interval && " · "}
                  {figure.interval &&
                    `interval ${format ? format(figure.interval[0]) : num(figure.interval[0], digits)}–${
                      format ? format(figure.interval[1]) : num(figure.interval[1], digits)
                    }`}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
