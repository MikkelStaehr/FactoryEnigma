"use client";

import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import { type InstancedMesh, MeshStandardMaterial, Object3D, SphereGeometry } from "three";

import type { FlowSegment, Vec3 } from "@/lib/flow";

const CAPACITY = 5000;
const SPEED = 7; // m/s along a segment
const RADIUS = 0.2;

interface Live {
  key: string;
  a: Vec3;
  b: Vec3;
  count: number; // shown now (damped)
  target: number;
  bottleneck: boolean;
}

function hash(i: number): number {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function damp(current: number, target: number, lambda: number, dt: number): number {
  return current + (target - current) * (1 - Math.exp(-lambda * dt));
}

/** Seeds moving between the stages; a segment's density follows its tons. The
 * segment that feeds the bottleneck is orange, and its seeds queue up at the end. */
export default function SeedFlow({ segments }: { segments: FlowSegment[] }) {
  const normal = useRef<InstancedMesh>(null);
  const accent = useRef<InstancedMesh>(null);
  const live = useRef(new Map<string, Live>());
  const dummy = useMemo(() => new Object3D(), []);
  const geometry = useMemo(() => new SphereGeometry(RADIUS, 8, 6), []);
  const mats = useMemo(
    () => ({
      normal: new MeshStandardMaterial({
        color: "#efe7d8",
        emissive: "#efe7d8",
        emissiveIntensity: 0.25,
        roughness: 0.6,
      }),
      accent: new MeshStandardMaterial({
        color: "#e2793a",
        emissive: "#e2793a",
        emissiveIntensity: 0.45,
        roughness: 0.6,
      }),
    }),
    [],
  );

  useFrame((state, dt) => {
    const map = live.current;
    const wanted = new Set<string>();
    for (const s of segments) {
      const key = `${s.from}>${s.to}`;
      wanted.add(key);
      const cur = map.get(key);
      if (cur) {
        cur.target = s.count;
        cur.bottleneck = s.bottleneck;
        for (let k = 0; k < 3; k++) {
          cur.a[k] = damp(cur.a[k]!, s.a[k]!, 4, dt);
          cur.b[k] = damp(cur.b[k]!, s.b[k]!, 4, dt);
        }
      } else {
        map.set(key, { key, a: [...s.a], b: [...s.b], count: 0, target: s.count, bottleneck: s.bottleneck });
      }
    }
    for (const [key, cur] of map) {
      if (!wanted.has(key)) cur.target = 0;
      cur.count = damp(cur.count, cur.target, 3, dt);
      if (cur.target === 0 && cur.count < 0.5) map.delete(key);
    }

    const t = state.clock.elapsedTime;
    let n = 0;
    let m = 0;
    let seed = 0;
    for (const cur of map.values()) {
      const [ax, ay, az] = cur.a;
      const [bx, by, bz] = cur.b;
      const length = Math.hypot(bx - ax, bz - az);
      const arc = Math.min(4, 0.8 + length * 0.05); // low, like conveyors
      const dx = (bz - az) / (length || 1); // perpendicular on the floor
      const dz = -(bx - ax) / (length || 1);
      const shown = Math.floor(cur.count);
      const total = Math.max(1, Math.round(cur.target || cur.count));
      const mesh = cur.bottleneck ? accent.current : normal.current;
      for (let i = 0; i < shown; i++) {
        const idx = cur.bottleneck ? m : n;
        if (idx >= CAPACITY || !mesh) break;
        const r = hash(seed + i);
        let u = (i / total + (t * SPEED) / Math.max(length, 1)) % 1;
        if (cur.bottleneck) u = 1 - (1 - u) * (1 - u); // they queue up before the step
        const lift = 4 * u * (1 - u) * arc;
        const side = (r - 0.5) * 1.4;
        const up = (hash(seed + i + 7) - 0.5) * 0.6;
        dummy.position.set(
          ax + (bx - ax) * u + dx * side,
          ay + (by - ay) * u + lift + up,
          az + (bz - az) * u + dz * side,
        );
        dummy.scale.setScalar(0.75 + r * 0.5);
        dummy.updateMatrix();
        mesh.setMatrixAt(idx, dummy.matrix);
        if (cur.bottleneck) m++;
        else n++;
      }
      seed += 997;
    }
    for (const [mesh, count] of [
      [normal.current, n],
      [accent.current, m],
    ] as const) {
      if (!mesh) continue;
      mesh.count = Math.min(count, CAPACITY);
      mesh.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <>
      <instancedMesh ref={normal} args={[geometry, mats.normal, CAPACITY]} frustumCulled={false} />
      <instancedMesh ref={accent} args={[geometry, mats.accent, CAPACITY]} frustumCulled={false} />
    </>
  );
}
