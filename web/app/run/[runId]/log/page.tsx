import { notFound } from "next/navigation";

import LogView, { type Order } from "@/components/log/LogView";
import { readManifest } from "@/lib/files";

export default async function LogPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{
    type?: string;
    agent?: string;
    stage?: string;
    q?: string;
    order?: string;
    focus?: string;
    round?: string;
  }>;
}) {
  const { runId } = await params;
  const query = await searchParams;
  const manifest = await readManifest(decodeURIComponent(runId));
  if (!manifest) notFound();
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
