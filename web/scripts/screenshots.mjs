// Screenshots of rounds of an exported run, with the locally installed Chrome.
//
//   pnpm dev                                   # in another terminal
//   pnpm screenshots <run_id> [rounds] [out]   # rounds: 1,4,10 (default); out: screenshots/
//
// Env: BASE_URL (default http://localhost:3000), CHROME_PATH, WIDTH, HEIGHT, SELECT (an
// element id to select in every shot), VIEW (plot: the whole plot instead of the hall),
// PAGE (log: the decision log scrolled to each round, instead of the 3D view).

import { mkdir } from "node:fs/promises";
import path from "node:path";

import { chromium } from "playwright-core";

const [runId, roundsArg = "1,4,10", outDir = "screenshots"] = process.argv.slice(2);
if (!runId) {
  console.error("usage: pnpm screenshots <run_id> [rounds] [out_dir]");
  process.exit(2);
}
const base = process.env.BASE_URL ?? "http://localhost:3000";
const chrome =
  process.env.CHROME_PATH ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const width = Number(process.env.WIDTH ?? 1600);
const height = Number(process.env.HEIGHT ?? 1000);
const select = process.env.SELECT;
const view = process.env.VIEW === "plot" ? "plot" : null;
const log = process.env.PAGE === "log";

await mkdir(outDir, { recursive: true });
const browser = await chromium.launch({
  executablePath: chrome,
  headless: true,
  args: ["--ignore-gpu-blocklist", "--enable-gpu-rasterization", "--use-angle=metal"],
});
const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 2 });
page.on("console", (msg) => {
  if (msg.type() === "error" || msg.type() === "warning") console.log(`[${msg.type()}] ${msg.text()}`);
});
page.on("pageerror", (err) => console.log(`[pageerror] ${err.message}`));

for (const round of roundsArg.split(",").map(Number)) {
  if (log) {
    const url = `${base}/run/${encodeURIComponent(runId)}/log?round=${round}`;
    await page.goto(url, { waitUntil: "networkidle" });
    await page.waitForFunction(() => window.__ubsLogReady === true, null, { timeout: 60_000 });
    await page.waitForTimeout(400);
    const file = path.join(outDir, `${runId}-log-round-${String(round).padStart(2, "0")}.png`);
    await page.screenshot({ path: file });
    console.log(file);
    continue;
  }
  const query = new URLSearchParams({ round: String(round) });
  if (select) query.set("select", select);
  if (view) query.set("view", view);
  const url = `${base}/run/${encodeURIComponent(runId)}?${query}`;
  await page.goto(url, { waitUntil: "networkidle" });
  await page.waitForFunction((r) => window.__ubsReady === r, round, { timeout: 90_000 });
  await page.waitForTimeout(1200); // let the transitions settle
  const file = path.join(outDir, `${runId}-round-${String(round).padStart(2, "0")}${view ? `-${view}` : ""}${select ? `-${select}` : ""}.png`);
  await page.screenshot({ path: file });
  console.log(file);
}
await browser.close();
