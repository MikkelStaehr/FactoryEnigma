"use client";

import { Grid } from "@react-three/drei";
import { type ThreeEvent, useFrame } from "@react-three/fiber";
import { easing } from "maath";
import { useMemo } from "react";
import {
  BufferGeometry,
  Float32BufferAttribute,
  LineBasicMaterial,
  MeshStandardMaterial,
} from "three";

import type { SceneLayout } from "@/lib/layout";
import { useView } from "@/lib/store";
import type { BuildingStatus } from "@/lib/types";

const WALL_H = 1.4;
const WALL_T = 0.35;

function lines(pts: number[]): BufferGeometry {
  const g = new BufferGeometry();
  g.setAttribute("position", new Float32BufferAttribute(pts, 3));
  return g;
}

/** The clear height as a thin frame: the ceiling outline and the corner posts. */
function ceilingFrame(w: number, d: number, h: number): BufferGeometry {
  const x = w / 2;
  const z = d / 2;
  return lines([
    -x, h, -z, x, h, -z,
    x, h, -z, x, h, z,
    x, h, z, -x, h, z,
    -x, h, z, -x, h, -z,
    -x, WALL_H, -z, -x, h, -z,
    x, WALL_H, -z, x, h, -z,
    x, WALL_H, z, x, h, z,
    -x, WALL_H, z, -x, h, z,
  ]);
}

/** A transparent material writes depth only once it is (nearly) opaque. */
function settle(mat: MeshStandardMaterial) {
  mat.depthWrite = mat.opacity > 0.97;
}

function Building({
  rect,
  height,
  status,
}: {
  rect: SceneLayout["buildings"][number]["rect"];
  height: number;
  status: BuildingStatus | undefined;
}) {
  const built = status === "existing" || status === "ready";
  // A building not ordered yet is not drawn at all; ordered, it is a ghost until built.
  const target = built ? 1 : status === "under_construction" ? 0.3 : status === "planned" ? 0.1 : 0;
  const mats = useMemo(
    () => ({
      floor: new MeshStandardMaterial({ color: "#1d1c19", roughness: 1, transparent: true }),
      wall: new MeshStandardMaterial({ color: "#2c2a26", roughness: 0.95, transparent: true }),
      frame: new LineBasicMaterial({ color: "#efe8da", transparent: true, opacity: 0.16 }),
    }),
    [],
  );
  useFrame((_, dt) => {
    easing.damp(mats.floor, "opacity", target, 0.3, dt);
    easing.damp(mats.wall, "opacity", target, 0.3, dt);
    easing.damp(mats.frame, "opacity", status ? 0.16 * Math.max(target, 0.4) : 0, 0.3, dt);
    settle(mats.wall);
    for (const m of [mats.floor, mats.wall, mats.frame]) m.visible = m.opacity > 0.005;
  });
  const frame = useMemo(() => ceilingFrame(rect.w, rect.d, height), [rect.w, rect.d, height]);
  const walls: { at: [number, number, number]; size: [number, number, number] }[] = [
    { at: [0, WALL_H / 2, -rect.d / 2], size: [rect.w, WALL_H, WALL_T] },
    { at: [0, WALL_H / 2, rect.d / 2], size: [rect.w, WALL_H, WALL_T] },
    { at: [-rect.w / 2, WALL_H / 2, 0], size: [WALL_T, WALL_H, rect.d] },
    { at: [rect.w / 2, WALL_H / 2, 0], size: [WALL_T, WALL_H, rect.d] },
  ];
  return (
    <group position={[rect.x, 0, rect.z]}>
      <mesh position={[0, 0.15, 0]} material={mats.floor} receiveShadow>
        <boxGeometry args={[rect.w, 0.3, rect.d]} />
      </mesh>
      {walls.map((w, i) => (
        <mesh key={i} position={w.at} material={mats.wall} castShadow receiveShadow>
          <boxGeometry args={w.size} />
        </mesh>
      ))}
      <lineSegments geometry={frame} material={mats.frame} />
    </group>
  );
}

const ZONE_TINT: Record<string, string> = {
  production: "#2a2723",
  warehouse: "#24231f",
  raw_receipt: "#272520",
  analysis_lab: "#23252a",
  utilities: "#262421",
  shipping: "#25241f",
  office: "#232220",
  other: "#232220",
};

/** The overflow row: a hatched strip along the zone's front wall, where what had no
 * room in the zone stands shrunk (the simulator has no space check). */
function OverflowRow({ rect }: { rect: SceneLayout["zones"][number]["rect"] }) {
  const geometry = useMemo(() => {
    const x0 = rect.x - rect.w / 2;
    const x1 = rect.x + rect.w / 2;
    const z0 = rect.z - rect.d / 2;
    const z1 = rect.z + rect.d / 2;
    const y = 0.34;
    const pts = [x0, y, z0, x1, y, z0, x1, y, z0, x1, y, z1, x1, y, z1, x0, y, z1, x0, y, z1, x0, y, z0];
    // Hatching at 45 degrees, every 1.2 m, clipped to the strip.
    for (let t = x0 - rect.d; t < x1; t += 1.2) {
      const a: [number, number] = [Math.max(t, x0), z1 - (Math.max(t, x0) - t)];
      const bx = Math.min(t + rect.d, x1);
      const b: [number, number] = [bx, z1 - (bx - t)];
      if (b[0] - a[0] > 0.05) pts.push(a[0], y, a[1], b[0], y, b[1]);
    }
    return lines(pts);
  }, [rect.x, rect.z, rect.w, rect.d]);
  return (
    <lineSegments geometry={geometry}>
      <lineBasicMaterial color="#b49a7c" transparent opacity={0.35} />
    </lineSegments>
  );
}

function Zone({ zone }: { zone: SceneLayout["zones"][number] }) {
  const { rect, element } = zone;
  const zoomToZone = useView((s) => s.zoomToZone);
  const select = useView((s) => s.select);
  const border = useMemo(() => {
    const x = rect.w / 2;
    const z = rect.d / 2;
    const y = 0.33;
    return lines([-x, y, -z, x, y, -z, x, y, -z, x, y, z, x, y, z, -x, y, z, -x, y, z, -x, y, -z]);
  }, [rect.w, rect.d]);
  return (
    <group position={[rect.x, 0, rect.z]}>
      {/* Double-click zooms into the zone. A click on its empty floor clears the selection,
          as a click outside the plant does (the floor now takes the clicks). */}
      <mesh
        position={[0, 0.31, 0]}
        rotation={[-Math.PI / 2, 0, 0]}
        receiveShadow
        onDoubleClick={(e: ThreeEvent<MouseEvent>) => {
          e.stopPropagation();
          zoomToZone(element.id);
        }}
        onClick={(e: ThreeEvent<MouseEvent>) => {
          if (e.delta <= 2) select(null);
        }}
      >
        <planeGeometry args={[rect.w - 0.6, rect.d - 0.6]} />
        <meshStandardMaterial color={ZONE_TINT[element.zone_kind] ?? "#232220"} roughness={1} />
      </mesh>
      <lineSegments geometry={border}>
        <lineBasicMaterial color="#efe8da" transparent opacity={0.09} />
      </lineSegments>
    </group>
  );
}

export default function Site({
  layout,
  buildingStatus,
  overflowZones,
}: {
  layout: SceneLayout;
  buildingStatus: Map<string, BuildingStatus>;
  /** Zones whose overflow row holds something standing in the round. */
  overflowZones: Set<string>;
}) {
  const { plot } = layout;
  const plotEdge = useMemo(() => {
    const x = plot.w / 2;
    const z = plot.d / 2;
    const y = 0.02;
    return lines([-x, y, -z, x, y, -z, x, y, -z, x, y, z, x, y, z, -x, y, z, -x, y, z, -x, y, -z]);
  }, [plot.w, plot.d]);
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.02, 0]} receiveShadow>
        <planeGeometry args={[1400, 1400]} />
        <meshStandardMaterial color="#0f0e0d" roughness={1} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 0]} receiveShadow>
        <planeGeometry args={[plot.w, plot.d]} />
        <meshStandardMaterial color="#151412" roughness={1} />
      </mesh>
      <Grid
        position={[0, 0.01, 0]}
        args={[plot.w, plot.d]}
        cellSize={5}
        cellThickness={0.5}
        cellColor="#22201d"
        sectionSize={25}
        sectionThickness={0.8}
        sectionColor="#2b2925"
        fadeDistance={600}
        fadeStrength={1}
      />
      <lineSegments geometry={plotEdge}>
        <lineBasicMaterial color="#efe8da" transparent opacity={0.07} />
      </lineSegments>
      {layout.buildings.map((b) => (
        <Building
          key={b.element.id}
          rect={b.rect}
          height={b.height}
          status={buildingStatus.get(b.element.id)}
        />
      ))}
      {layout.zones
        .filter((z) => buildingStatus.has(z.buildingId))
        .map((z) => (
          <Zone key={z.element.id} zone={z} />
        ))}
      {layout.zones.map((z) => {
        const strip = layout.zoneLayouts.get(z.element.id)?.overflow;
        return strip && overflowZones.has(z.element.id) ? <OverflowRow key={z.element.id} rect={strip} /> : null;
      })}
    </group>
  );
}
