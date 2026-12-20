import Link from "next/link";

import { readIndex } from "@/lib/files";

import styles from "./home.module.css";

// The list of runs is read on every request, so a new export shows without a rebuild.
export const dynamic = "force-dynamic";

export default async function Home() {
  const index = await readIndex();
  const runs = index?.runs ?? [];
  return (
    <main className={styles.main}>
      <header className={styles.header}>
        <span className="label">UBS Greenfield · fase 4</span>
        <h1>Kørsler</h1>
        <p className="muted">Vælg en kørsel for at se anlægget runde for runde.</p>
      </header>
      {runs.length === 0 ? (
        <div className={styles.empty}>
          <p>Ingen eksporterede kørsler endnu. Eksportér en kørsel fra repoets rod:</p>
          <pre className="mono">uv run --project sim ubs-sim export-web &lt;run_id&gt;</pre>
        </div>
      ) : (
        <ul className={styles.list}>
          {runs.map((run) => (
            <li key={run.run_id}>
              <Link href={`/run/${encodeURIComponent(run.run_id)}`} className={styles.run}>
                <span className={styles.runId}>{run.run_id}</span>
                <span className="mono muted">
                  {run.scenario} · runde {run.rounds[0]}–{run.rounds[run.rounds.length - 1]}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
