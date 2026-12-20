import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // drei <Html> makes its own React roots; strict mode double-mounts them and React 19
  // logs an unmount race, so the scene runs without it.
  reactStrictMode: false,
  devIndicators: false,
  // Do not write AGENTS.md into web/ on `next dev` (the repo's CLAUDE.md is the guide).
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
