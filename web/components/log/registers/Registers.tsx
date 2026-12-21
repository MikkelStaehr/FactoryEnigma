"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useMemo } from "react";

import type { RegisterTab } from "@/lib/registers";
import type { Manifest } from "@/lib/types";
import { useDecisionLog } from "@/lib/useDecisionLog";
import { useRegisters } from "@/lib/useRegisters";

import logStyles from "../log.module.css";
import LogHeader from "../LogHeader";
import OrdersTab from "./OrdersTab";
import styles from "./registers.module.css";
import ResearchTab from "./ResearchTab";
import StaffTab from "./StaffTab";

declare global {
  interface Window {
    __ubsLogReady?: boolean;
  }
}

export interface RegisterProps {
  manifest: Manifest;
  query: Record<string, string>;
}

/** The log's registers: Bestillinger, Research and Personale, beside the feed. */
export default function Registers({
  manifest,
  tab,
  query,
}: {
  manifest: Manifest;
  tab: RegisterTab;
  query: Record<string, string>;
}) {
  // The address as it is now: on the way back it holds the row marked before leaving,
  // which the server's (cached) render of the page does not know.
  const search = useSearchParams();
  const current = useMemo(() => ({ ...query, ...Object.fromEntries(search.entries()) }), [query, search]);
  const reg = useRegisters(manifest.run_id);
  const log = useDecisionLog(manifest.run_id);
  const file = reg.status === "ready" ? reg.file : null;
  const decisions = log.status === "ready" ? log.file : null;
  const ready = file !== null && log.status !== "loading";

  // Signal the screenshot script, and bring the selected row into view.
  useEffect(() => {
    if (!ready) return;
    const sel = current.sel;
    if (sel) document.getElementById(`row-${sel}`)?.scrollIntoView({ block: "center" });
    window.__ubsLogReady = true;
    document.documentElement.dataset.ready = "log";
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the data is in
  }, [ready]);

  const props = { manifest, query: current };
  return (
    <div className={logStyles.page}>
      <LogHeader manifest={manifest} tab={tab} />
      <main className={styles.wrap}>
        {reg.status === "loading" && <p className={styles.empty}>Indlæser registrene …</p>}
        {reg.status === "error" && <p className={styles.empty}>Registrene kunne ikke hentes: {reg.message}</p>}
        {reg.status === "missing" && (
          <p className={styles.empty}>
            Kørslen er eksporteret uden registre (registers.json). Eksportér den igen:
            <br />
            <code>uv run --project sim ubs-sim export-web {manifest.run_id}</code>
          </p>
        )}
        {file && log.status !== "loading" && (
          <>
            {tab === "orders" && <OrdersTab {...props} reg={file} log={decisions} />}
            {tab === "research" && <ResearchTab {...props} reg={file} log={decisions} />}
            {tab === "staff" && <StaffTab {...props} reg={file} log={decisions} />}
            {log.status === "missing" && (
              <p className={styles.summary}>
                Kørslen har ingen beslutningslog, så hvem der foreslog, begrundelser og reserver mangler.
              </p>
            )}
          </>
        )}
      </main>
    </div>
  );
}
