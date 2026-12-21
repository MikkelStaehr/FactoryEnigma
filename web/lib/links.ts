/** Addresses of the run's two views: the plant in 3D and the decision log. */

export function href3d(runId: string, round?: number, select?: string | null): string {
  const q = new URLSearchParams();
  if (round !== undefined) q.set("round", String(round));
  if (select) q.set("select", select);
  const query = q.toString();
  return `/run/${encodeURIComponent(runId)}${query ? `?${query}` : ""}`;
}

export function hrefLog(runId: string, opts: { round?: number; focus?: string } = {}): string {
  const q = new URLSearchParams();
  if (opts.round !== undefined) q.set("round", String(opts.round));
  if (opts.focus) q.set("focus", opts.focus);
  const query = q.toString();
  return `/run/${encodeURIComponent(runId)}/log${query ? `?${query}` : ""}`;
}
