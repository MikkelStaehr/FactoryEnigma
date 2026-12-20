import type { NextConfig } from "next";

// Next 16 serves its dev resources (HMR socket, client chunks) only to localhost. From
// another host the page never hydrates (it stays on the server's first render) and the
// HMR socket retries every second. Allow the loopback address, and any extra hosts in
// UBS_WEB_DEV_ORIGINS (comma-separated, e.g. this machine's LAN address).
const extraDevOrigins = (process.env.UBS_WEB_DEV_ORIGINS ?? "")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);

const nextConfig: NextConfig = {
  // drei and R3F roots are not strict-mode safe in React 19 (double mounting).
  reactStrictMode: false,
  devIndicators: false,
  allowedDevOrigins: ["127.0.0.1", ...extraDevOrigins],
  // Do not write AGENTS.md into web/ on `next dev` (the repo's CLAUDE.md is the guide).
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
