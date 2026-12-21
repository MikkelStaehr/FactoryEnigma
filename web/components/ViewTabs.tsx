import Link from "next/link";

import { href3d, hrefLog } from "@/lib/links";

import styles from "./ViewTabs.module.css";

/** The run's two views: the plant in 3D and the decision log. */
export default function ViewTabs({
  runId,
  current,
  round,
}: {
  runId: string;
  current: "3d" | "log";
  round?: number;
}) {
  return (
    <nav className={styles.tabs} aria-label="Visning">
      <Link href={href3d(runId, round)} aria-current={current === "3d" ? "page" : undefined}>
        3D
      </Link>
      <Link href={hrefLog(runId, { round })} aria-current={current === "log" ? "page" : undefined}>
        Log
      </Link>
    </nav>
  );
}
