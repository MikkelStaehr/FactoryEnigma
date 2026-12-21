import Link from "next/link";
import type { ReactNode } from "react";

import { hrefLog } from "@/lib/links";
import { type LogTab, TABS } from "@/lib/registers";
import type { Manifest } from "@/lib/types";

import ViewTabs from "../ViewTabs";
import styles from "./log.module.css";

/** The log's top bar: 3D | Log, the run, and the tabs Feed | Bestillinger | Research |
 * Personale; `children` sit at the right (the feed's order). */
export default function LogHeader({
  manifest,
  tab,
  round,
  children,
}: {
  manifest: Manifest;
  tab: LogTab;
  round?: number | null;
  children?: ReactNode;
}) {
  return (
    <header className={styles.top}>
      <div className={styles.topInner} data-wide={tab !== "feed" || undefined}>
        <ViewTabs runId={manifest.run_id} current="log" round={round ?? manifest.rounds[0]} />
        <div className={styles.heading}>
          <span className="label">{manifest.run_id}</span>
          <h1>Beslutningslog</h1>
        </div>
        <nav className={styles.tabs} aria-label="Logens faner">
          {TABS.map((t) => (
            <Link key={t.id} href={hrefLog(manifest.run_id, { tab: t.id })} aria-current={t.id === tab ? "page" : undefined}>
              {t.label}
            </Link>
          ))}
        </nav>
        {children}
      </div>
    </header>
  );
}
