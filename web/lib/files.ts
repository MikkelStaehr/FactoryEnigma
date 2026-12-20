import { readFile } from "node:fs/promises";
import path from "node:path";

import type { Manifest, RunIndex } from "./types";

const RUNS_DIR = path.join(process.cwd(), "public", "runs");
const RUN_ID = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

async function readJson<T>(file: string): Promise<T | null> {
  try {
    return JSON.parse(await readFile(file, "utf-8")) as T;
  } catch {
    return null;
  }
}

export function readIndex(): Promise<RunIndex | null> {
  return readJson<RunIndex>(path.join(RUNS_DIR, "index.json"));
}

export function readManifest(runId: string): Promise<Manifest | null> {
  if (!RUN_ID.test(runId) || runId.includes("..")) return Promise.resolve(null);
  return readJson<Manifest>(path.join(RUNS_DIR, runId, "manifest.json"));
}
