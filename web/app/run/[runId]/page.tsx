import { notFound } from "next/navigation";

import RunView from "@/components/RunView";
import { readManifest } from "@/lib/files";

export default async function RunPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{ round?: string; select?: string; view?: string }>;
}) {
  const { runId } = await params;
  const query = await searchParams;
  const manifest = await readManifest(decodeURIComponent(runId));
  if (!manifest) notFound();
  const asked = Number(query.round);
  const round = manifest.rounds.includes(asked) ? asked : (manifest.rounds[0] ?? 1);
  return (
    <RunView
      manifest={manifest}
      initialRound={round}
      initialSelected={query.select ?? null}
      initialView={query.view === "plot" ? "plot" : "hall"}
    />
  );
}
