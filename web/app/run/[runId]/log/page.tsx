import { notFound } from "next/navigation";

import LogView, { type Order } from "@/components/log/LogView";
import Registers from "@/components/log/registers/Registers";
import { readManifest } from "@/lib/files";
import { tabOf } from "@/lib/registers";

export default async function LogPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { runId } = await params;
  const raw = await searchParams;
  const query: Record<string, string> = {};
  for (const [k, v] of Object.entries(raw)) {
    const value = Array.isArray(v) ? v[0] : v;
    if (value !== undefined) query[k] = value;
  }
  const manifest = await readManifest(decodeURIComponent(runId));
  if (!manifest) notFound();
  const tab = tabOf(query.tab);
  if (tab !== "feed") return <Registers key={tab} manifest={manifest} tab={tab} query={query} />;
  const round = Number(query.round);
  return (
    <LogView
      manifest={manifest}
      initialFilter={{
        type: query.type ?? "",
        agent: query.agent ?? "",
        stage: query.stage ?? "",
        q: query.q ?? "",
      }}
      initialOrder={(query.order === "oldest" ? "oldest" : "newest") satisfies Order}
      focus={query.focus ?? null}
      round={manifest.rounds.includes(round) ? round : null}
    />
  );
}
