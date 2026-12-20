"use client";

import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import {
  Color,
  IcosahedronGeometry,
  type InstancedMesh,
  MeshBasicMaterial,
  Object3D,
} from "three";

import { FLOW_HEIGHT, type FlowSegment, type Vec2 } from "@/lib/flow";
import { type Tone, TONE_COLOR } from "@/lib/lines";

const CAPACITY = 12000;
const SPEED = 2.6; // m/s: a calm stream
const RADIUS = 0.085;
const ACCENT = "#e2793a";

interface Live {
  path: Vec2[];
  cum: number[]; // distance along the path at each point
  length: number;
  count: number; // shown now (damped)
  target: number;
  tone: Tone;
  bottleneck: boolean;
  seed: number;
}

function hash(i: number): number {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function damp(current: number, target: number, lambda: number, dt: number): number {
  return current + (target - current) * (1 - Math.exp(-lambda * dt));
}

function cumulative(path: Vec2[]): number[] {
  const cum = [0];
  for (let i = 1; i < path.length; i++) {
    cum.push(cum[i - 1]! + Math.hypot(path[i]![0] - path[i - 1]![0], path[i]![1] - path[i - 1]![1]));
  }
  return cum;
}

/** The point at distance ``s`` along the path, and the direction there. */
function along(live: Live, s: number, out: { x: number; z: number; dx: number; dz: number }) {
  const { path, cum } = live;
  let lo = 0;
  let hi = cum.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (cum[mid]! <= s) lo = mid;
    else hi = mid;
  }
  const a = path[lo]!;
  const b = path[hi]!;
  const seg = cum[hi]! - cum[lo]! || 1;
  const t = (s - cum[lo]!) / seg;
  out.x = a[0] + (b[0] - a[0]) * t;
  out.z = a[1] + (b[1] - a[1]) * t;
  out.dx = (b[0] - a[0]) / seg;
  out.dz = (b[1] - a[1]) / seg;
}

/** Seeds moving along the aisles; a stream's density follows its tons, its colour its
 * line. The stream into the bottleneck is orange, and its seeds queue before the step. */
export default function SeedFlow({ segments }: { segments: FlowSegment[] }) {
  const mesh = useRef<InstancedMesh>(null);
  const live = useRef(new Map<string, Live>());
  const dummy = useMemo(() => new Object3D(), []);
  const geometry = useMemo(() => new IcosahedronGeometry(RADIUS, 1), []);
  const material = useMemo(() => new MeshBasicMaterial({ color: "#ffffff" }), []);
  const colors = useMemo(() => {
    const map = new Map<string, Color>();
    for (const [tone, hex] of Object.entries(TONE_COLOR)) {
      map.set(tone, new Color(hex).multiplyScalar(1.12));
    }
    map.set("accent", new Color(ACCENT));
    return map;
  }, []);
  const point = useMemo(() => ({ x: 0, z: 0, dx: 0, dz: 0 }), []);

  useFrame((state, dt) => {
    const map = live.current;
    const wanted = new Set<string>();
    segments.forEach((s, i) => {
      wanted.add(s.key);
      const cur = map.get(s.key);
      if (cur) {
        cur.target = s.count;
        cur.tone = s.tone;
        cur.bottleneck = s.bottleneck;
      } else {
        map.set(s.key, {
          path: s.path,
          cum: cumulative(s.path),
          length: s.length,
          count: 0,
          target: s.count,
          tone: s.tone,
          bottleneck: s.bottleneck,
          seed: (i + 1) * 997,
        });
      }
    });
    for (const [key, cur] of map) {
      if (!wanted.has(key)) cur.target = 0;
      cur.count = damp(cur.count, cur.target, 3, dt);
      if (cur.target === 0 && cur.count < 0.5) map.delete(key);
    }

    const m = mesh.current;
    if (!m) return;
    const t = state.clock.elapsedTime;
    let n = 0;
    for (const cur of map.values()) {
      const shown = Math.floor(cur.count);
      const total = Math.max(1, Math.round(cur.target || cur.count));
      const color = colors.get(cur.bottleneck ? "accent" : cur.tone)!;
      for (let i = 0; i < shown && n < CAPACITY; i++) {
        const r = hash(cur.seed + i);
        let u = (i / total + (t * SPEED) / Math.max(cur.length, 1)) % 1;
        if (cur.bottleneck) u = 1 - (1 - u) * (1 - u); // they queue up before the step
        along(cur, u * cur.length, point);
        const side = (r - 0.5) * 0.32; // a thin stream
        dummy.position.set(
          point.x - point.dz * side,
          FLOW_HEIGHT + (hash(cur.seed + i + 7) - 0.5) * 0.12,
          point.z + point.dx * side,
        );
        dummy.scale.setScalar(0.8 + r * 0.4);
        dummy.updateMatrix();
        m.setMatrixAt(n, dummy.matrix);
        m.setColorAt(n, color);
        n++;
      }
    }
    m.count = n;
    m.instanceMatrix.needsUpdate = true;
    if (m.instanceColor) m.instanceColor.needsUpdate = true;
  });

  return <instancedMesh ref={mesh} args={[geometry, material, CAPACITY]} frustumCulled={false} />;
}
