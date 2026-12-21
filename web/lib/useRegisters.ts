"use client";

import { useEffect, useState } from "react";

import { fetchRegisters } from "./data";
import type { RegistersFile } from "./registers";

export type RegistersState =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "error"; message: string }
  | { status: "ready"; file: RegistersFile };

/** The run's registers.json, fetched once per run. */
export function useRegisters(runId: string): RegistersState {
  const [state, setState] = useState<RegistersState>({ status: "loading" });
  useEffect(() => {
    let live = true;
    fetchRegisters(runId).then(
      (file) => live && setState(file ? { status: "ready", file } : { status: "missing" }),
      (err: unknown) => live && setState({ status: "error", message: String(err) }),
    );
    return () => {
      live = false;
    };
  }, [runId]);
  return state;
}
