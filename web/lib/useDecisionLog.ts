"use client";

import { useEffect, useState } from "react";

import { fetchDecisions } from "./data";
import type { DecisionLogFile } from "./decisions";

export type LogState =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "error"; message: string }
  | { status: "ready"; file: DecisionLogFile };

/** The run's decision log, fetched once per run and shared by the views. */
export function useDecisionLog(runId: string): LogState {
  const [state, setState] = useState<LogState>({ status: "loading" });
  useEffect(() => {
    let live = true;
    fetchDecisions(runId).then(
      (file) => live && setState(file ? { status: "ready", file } : { status: "missing" }),
      (err: unknown) => live && setState({ status: "error", message: String(err) }),
    );
    return () => {
      live = false;
    };
  }, [runId]);
  return state;
}
