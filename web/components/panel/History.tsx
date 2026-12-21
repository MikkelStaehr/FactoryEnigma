"use client";

import Link from "next/link";
import { useMemo } from "react";

import {
  ACTION_LABEL,
  buildIndex,
  elementHistory,
  type FeedItem,
  itemTitle,
  REJECTED_BY,
} from "@/lib/decisions";
import { hrefLog } from "@/lib/links";
import { useView } from "@/lib/store";
import { useDecisionLog } from "@/lib/useDecisionLog";
import type { Manifest } from "@/lib/types";

import logStyles from "../log/log.module.css";
import styles from "./panel.module.css";

function kindText(item: FeedItem): string {
  switch (item.kind) {
    case "decision":
      return ACTION_LABEL[item.entry.action] ?? "Beslutning";
    case "rejection":
      return `${item.entry.action ? (ACTION_LABEL[item.entry.action] ?? "Forslag") : "Forslag"} · afvist af ${REJECTED_BY[item.entry.by]}`;
    case "debate":
      return item.entry.winner ? `Uenighed · ${item.entry.winner} vandt` : "Uenighed";
    case "steering":
      return "Styregruppen";
    default:
      return "";
  }
}

/** Every decision, rejection and disagreement about the element, from the decision log.
 * A row moves the 3D view to its round; "log" opens the card in the log. */
export default function History({ manifest, elementId }: { manifest: Manifest; elementId: string }) {
  const state = useDecisionLog(manifest.run_id);
  const setRound = useView((s) => s.setRound);
  const file = state.status === "ready" ? state.file : null;
  const index = useMemo(() => buildIndex(file, manifest), [file, manifest]);
  const items = useMemo(() => (file ? elementHistory(elementId, file, index) : []), [file, elementId, index]);
  if (state.status === "missing" || state.status === "error") return null;
  return (
    <div className={styles.historyBlock}>
      <span className="label">Historik</span>
      {state.status === "loading" ? (
        <p className="muted">Indlæser …</p>
      ) : items.length === 0 ? (
        <p className={styles.note}>Ingen beslutninger eller uenigheder om det i loggen.</p>
      ) : (
        <ol className={logStyles.history}>
          {items.map(({ item, round }) => (
            <li key={item.key} className={logStyles.historyItem} data-rejected={item.kind === "rejection" || undefined}>
              <button className={logStyles.historyRound} onClick={() => setRound(round)} title="Vis runden i 3D">
                r{round}
              </button>
              <button className={logStyles.historyMain} onClick={() => setRound(round)} title="Vis runden i 3D">
                <span className={logStyles.historyKind}>{kindText(item)}</span>
                <span className={logStyles.historyText}>{itemTitle(item, manifest)}</span>
              </button>
              <Link className={logStyles.historyLink} href={hrefLog(manifest.run_id, { focus: item.key })}>
                log →
              </Link>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
