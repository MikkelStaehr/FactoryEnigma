"use client";

import { useEffect, useState } from "react";

import { fetchDecisions, hasDecisionLog } from "./data";
import type { DecisionLogFile } from "./decisions";
import type { Manifest } from "./types";

export type LogState =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "error"; message: string }
  | { status: "ready"; file: DecisionLogFile };

/** The run's decision log, fetched once per run and shared by the views. */
export function useDecisionLog(manifest: Manifest): LogState {
  const runId = manifest.run_id;
  const expected = hasDecisionLog(manifest);
  const [state, setState] = useState<LogState>({ status: "loading" });
  useEffect(() => {
    let live = true;
    fetchDecisions(runId, expected).then(
      (file) => live && setState(file ? { status: "ready", file } : { status: "missing" }),
      (err: unknown) => live && setState({ status: "error", message: String(err) }),
    );
    return () => {
      live = false;
    };
  }, [runId, expected]);
  return state;
}
