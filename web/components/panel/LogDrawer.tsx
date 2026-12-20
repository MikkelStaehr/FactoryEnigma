"use client";

import { X } from "lucide-react";
import { useMemo, useRef } from "react";

import { parseMonthLog } from "@/lib/monthlog";
import { useView } from "@/lib/store";

import Markdown from "./Markdown";
import styles from "./panel.module.css";

/** The whole month log of the round, in a wider reading view over the scene. */
export default function LogDrawer() {
  const open = useView((s) => s.logOpen);
  const setOpen = useView((s) => s.setLogOpen);
  const data = useView((s) => s.rounds[s.round]);
  const body = useRef<HTMLDivElement>(null);
  const md = data?.log_md;
  const log = useMemo(() => (md ? parseMonthLog(md) : null), [md]);
  if (!open || !log) return null;

  return (
    <div className={styles.drawerBackdrop} onClick={() => setOpen(false)}>
      <section
        className={styles.drawer}
        onClick={(e) => e.stopPropagation()}
        aria-label="Månedslog"
      >
        <header className={styles.drawerHead}>
          <div>
            <span className="label">Månedslog</span>
            <h2>{log.title.replace(/^Månedslog:\s*/, "")}</h2>
          </div>
          <button className={styles.icon} onClick={() => setOpen(false)} aria-label="Luk">
            <X size={18} strokeWidth={1.25} />
          </button>
        </header>
        <nav className={styles.drawerNav}>
          {log.sections.map((s) => (
            <button
              key={s.slug}
              onClick={() =>
                body.current
                  ?.querySelector(`#log-${s.slug}`)
                  ?.scrollIntoView({ behavior: "smooth", block: "start" })
              }
            >
              {s.heading}
            </button>
          ))}
        </nav>
        <div className={styles.drawerBody} ref={body}>
          {log.intro && <Markdown text={log.intro} className={styles.drawerIntro} />}
          {log.sections.map((s) => (
            <article key={s.slug} id={`log-${s.slug}`} className={styles.logSection}>
              <h3>{s.heading}</h3>
              <Markdown text={s.body || "–"} />
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
