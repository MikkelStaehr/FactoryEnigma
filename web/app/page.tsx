import Link from "next/link";

import { readIndex } from "@/lib/files";
import { groupRuns, KIND_LABEL, runKind } from "@/lib/runs";
import type { RunIndexEntry } from "@/lib/types";

import styles from "./home.module.css";

// The list of runs is read on every request, so a new export shows without a rebuild.
export const dynamic = "force-dynamic";

function RunList({ runs, test }: { runs: RunIndexEntry[]; test?: boolean }) {
  return (
    <ul className={styles.list}>
      {runs.map((run) => {
        const kind = runKind(run);
        return (
          <li key={run.run_id}>
            <Link
              href={`/run/${encodeURIComponent(run.run_id)}`}
              className={styles.run}
              data-test={test || undefined}
            >
              <span className={styles.runId}>
                {run.run_id}
                {test && <span className={styles.kind}>{kind ? KIND_LABEL[kind] : "testkørsel"}</span>}
              </span>
              <span className="mono muted">
                {run.scenario} · runde {run.rounds[0]}–{run.rounds[run.rounds.length - 1]}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export default async function Home() {
  const index = await readIndex();
  const { real, tests } = groupRuns(index?.runs ?? []);
  return (
    <main className={styles.main}>
      <header className={styles.header}>
        <span className="label">UBS Greenfield · fase 4</span>
        <h1>Kørsler</h1>
        <p className="muted">Vælg en kørsel for at se anlægget runde for runde.</p>
      </header>
      {real.length + tests.length === 0 ? (
        <div className={styles.empty}>
          <p>Ingen eksporterede kørsler endnu. Eksportér en kørsel fra repoets rod:</p>
          <pre className="mono">uv run --project sim ubs-sim export-web &lt;run_id&gt;</pre>
        </div>
      ) : (
        <>
          {real.length > 0 ? (
            <RunList runs={real} />
          ) : (
            <p className="muted">Ingen kørsler med agentteamet endnu.</p>
          )}
          {tests.length > 0 && (
            <section className={styles.tests}>
              <h2>Testkørsler</h2>
              <p className="muted">Mock-LLM, scriptede planer og demoer: ikke agentteamets rigtige kørsler.</p>
              <RunList runs={tests} test />
            </section>
          )}
        </>
      )}
    </main>
  );
}
