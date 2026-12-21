"use client";

import { useEffect } from "react";

/** Keep these values in the address (null: left out), without a new history entry. */
export function useAddress(values: Record<string, string | null>): void {
  const key = JSON.stringify(values);
  useEffect(() => {
    const want = JSON.parse(key) as Record<string, string | null>;
    const url = new URL(window.location.href);
    if (Object.entries(want).every(([k, v]) => url.searchParams.get(k) === v)) return;
    for (const [k, v] of Object.entries(want)) {
      if (v === null) url.searchParams.delete(k);
      else url.searchParams.set(k, v);
    }
    window.history.replaceState(window.history.state, "", url);
  }, [key]);
}

/** Mark a row in the address before leaving the page, so it is marked on the way back. */
export function markInAddress(key: string, value: string): void {
  const url = new URL(window.location.href);
  url.searchParams.set(key, value);
  window.history.replaceState(window.history.state, "", url);
}
