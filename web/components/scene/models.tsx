"use client";

/**
 * Procedural models: simple, clay-like shapes per kind of equipment, scaled to the
 * element's footprint and height. Every mesh uses one of the element's two materials
 * (body, detail), so a status change fades the whole model at once.
 *
 * A model is built along its long axis (local x, length L) with width W (local z);
 * the caller turns it when the element is deeper than it is wide.
 */

import type { ReactNode } from "react";
import type { Material, Object3D } from "three";

import type { PlacedElement } from "@/lib/types";

export type ModelKind =
  | "cleaner"
  | "grinder"
  | "steeping"
  | "pelleting"
  | "coater"
  | "packer"
  | "palletizer"
  | "silo"
  | "warehouse"
  | "power"
  | "heat"
  | "air"
  | "extraction"
  | "lab"
  | "cabinet";

export type Spin = (axis: "x" | "y" | "z", speed: number) => (obj: Object3D | null) => void;

export interface ModelProps {
  L: number;
  W: number;
  h: number;
  body: Material;
  detail: Material;
  spin: Spin;
}

const STAGE_MODEL: Record<string, ModelKind> = {
  pre_cleaning: "cleaner",
  cleaning_calibration: "cleaner",
  optical_sorting: "cleaner",
  grinding: "grinder",
  steeping: "steeping",
  priming: "steeping",
  pelleting: "pelleting",
  coating: "coater",
  packing: "packer",
  palletizing: "palletizer",
};

export function modelKind(e: PlacedElement): ModelKind {
  switch (e.kind) {
    case "legacy":
      return STAGE_MODEL[e.stage] ?? "cabinet";
    case "machine":
      if (e.category === "lab_instrument") return "lab";
      if (e.category === "process" && e.stage) return STAGE_MODEL[e.stage] ?? "cabinet";
      return "cabinet";
    case "buffer":
      return e.buffer_kind === "warehouse" || e.buffer_kind === "bag_store" ? "warehouse" : "silo";
    case "utility":
      return (
        { power: "power", heat: "heat", compressed_air: "air", extraction: "extraction" } as const
      )[e.utility_kind];
  }
}

// ------------------------------------------------------------------ primitives

function Box({
  size,
  at,
  mat,
  rot,
}: {
  size: [number, number, number];
  at: [number, number, number];
  mat: Material;
  rot?: [number, number, number];
}) {
  return (
    <mesh position={at} rotation={rot} material={mat} castShadow receiveShadow>
      <boxGeometry args={size} />
    </mesh>
  );
}

function Cyl({
  r,
  r2,
  len,
  at,
  mat,
  rot,
  seg = 28,
}: {
  r: number;
  r2?: number;
  len: number;
  at: [number, number, number];
  mat: Material;
  rot?: [number, number, number];
  seg?: number;
}) {
  return (
    <mesh position={at} rotation={rot} material={mat} castShadow receiveShadow>
      <cylinderGeometry args={[r2 ?? r, r, len, seg]} />
    </mesh>
  );
}

const HALF_PI = Math.PI / 2;

// ------------------------------------------------------------------ models

function Cleaner({ L, W, h, body, detail }: ModelProps) {
  const decks = [0.58, 0.68, 0.78];
  return (
    <>
      <Box size={[L * 0.92, h * 0.12, W * 0.9]} at={[0, h * 0.06, 0]} mat={detail} />
      <Box size={[L * 0.86, h * 0.42, W * 0.78]} at={[0, h * 0.33, 0]} mat={body} />
      {decks.map((y, i) => (
        <Box
          key={y}
          size={[L * 0.9, h * 0.035, W * 0.84]}
          at={[(i - 1) * L * 0.02, h * y, 0]}
          mat={i % 2 ? detail : body}
        />
      ))}
      <Cyl r={Math.min(W, L) * 0.13} len={h * 0.16} at={[L * 0.32, h * 0.9, 0]} mat={body} />
      <Cyl
        r={0.05}
        r2={Math.min(W, L) * 0.13}
        len={h * 0.12}
        at={[L * 0.32, h * 0.76, 0]}
        mat={detail}
      />
    </>
  );
}

function Grinder({ L, W, h, body, detail, spin }: ModelProps) {
  const r = Math.min(W * 0.34, h * 0.3);
  return (
    <>
      <Box size={[L * 0.9, h * 0.22, W * 0.8]} at={[0, h * 0.11, 0]} mat={detail} />
      <group position={[0, h * 0.22 + r, 0]} ref={spin("x", 0.8)}>
        <Cyl r={r} len={L * 0.78} at={[0, 0, 0]} rot={[0, 0, HALF_PI]} mat={body} />
        <Box size={[L * 0.8, r * 0.18, r * 2.05]} at={[0, 0, 0]} mat={detail} />
      </group>
      <Cyl r={0.08} r2={W * 0.3} len={h * 0.26} at={[-L * 0.25, h * 0.86, 0]} mat={body} />
    </>
  );
}

function Steeping({ L, W, h, body, detail }: ModelProps) {
  const tanks = Math.max(2, Math.min(4, Math.round(L / Math.max(W * 0.6, 1.2))));
  const r = Math.min(W * 0.32, (L * 0.62) / tanks / 2.2);
  const span = L * 0.62;
  return (
    <>
      {Array.from({ length: tanks }, (_, i) => {
        const x = -L / 2 + L * 0.08 + r + (i * (span - 2 * r)) / Math.max(1, tanks - 1);
        return (
          <group key={i} position={[x, 0, 0]}>
            <Cyl r={r} len={h * 0.7} at={[0, h * 0.42, 0]} mat={body} />
            <Cyl r={r * 0.2} r2={r} len={h * 0.12} at={[0, h * 0.01 + h * 0.06, 0]} mat={detail} />
            <Cyl r={r * 1.02} r2={r * 0.5} len={h * 0.1} at={[0, h * 0.82, 0]} mat={detail} />
          </group>
        );
      })}
      <Box size={[L * 0.26, h * 0.55, W * 0.8]} at={[L * 0.34, h * 0.275, 0]} mat={detail} />
      <Box size={[L * 0.2, h * 0.12, W * 0.6]} at={[L * 0.34, h * 0.61, 0]} mat={body} />
    </>
  );
}

function Pelleting({ L, W, h, body, detail, spin }: ModelProps) {
  const pans = Math.max(3, Math.min(12, Math.round(L / 2.8)));
  const panR = Math.min(W * 0.16, (L * 0.9) / pans / 2.3, 1.6);
  const tunnelW = W * 0.34;
  const zPans = -W / 2 + W * 0.08 + panR;
  const zTunnel = W / 2 - W * 0.06 - tunnelW / 2;
  return (
    <>
      {/* Dryer tunnel along the line */}
      <Box size={[L * 0.92, h * 0.5, tunnelW]} at={[0, h * 0.25, zTunnel]} mat={body} />
      <Box size={[L * 0.92, h * 0.06, tunnelW * 1.05]} at={[0, h * 0.53, zTunnel]} mat={detail} />
      <Box size={[L * 0.1, h * 0.95, tunnelW * 0.6]} at={[L * 0.4, h * 0.475, zTunnel]} mat={detail} />
      {/* Rotary pans on pedestals */}
      {Array.from({ length: pans }, (_, i) => {
        const x = -L * 0.44 + panR + (i * (L * 0.88 - 2 * panR)) / Math.max(1, pans - 1);
        return (
          <group key={i} position={[x, 0, zPans]}>
            <Cyl r={panR * 0.25} len={h * 0.32} at={[0, h * 0.16, 0]} mat={detail} />
            <group position={[0, h * 0.36, 0]} rotation={[0.55, 0, 0]}>
              <group ref={spin("y", 1.4)}>
                <Cyl r={panR} r2={panR * 1.05} len={panR * 0.5} at={[0, 0, 0]} mat={body} />
              </group>
            </group>
            <Box size={[panR * 0.5, h * 0.18, panR * 0.5]} at={[0, h * 0.78, panR * 0.2]} mat={detail} />
          </group>
        );
      })}
      {/* Feed conveyor between pans and tunnel */}
      <Box size={[L * 0.9, h * 0.04, W * 0.06]} at={[0, h * 0.62, (zPans + zTunnel) / 2]} mat={detail} />
    </>
  );
}

function Coater({ L, W, h, body, detail, spin }: ModelProps) {
  const r = Math.min(L, W) * 0.38;
  const legs: [number, number][] = [
    [-1, -1],
    [1, -1],
    [-1, 1],
    [1, 1],
  ];
  return (
    <>
      {legs.map(([sx, sz]) => (
        <Box
          key={`${sx}${sz}`}
          size={[0.12, h * 0.45, 0.12]}
          at={[sx * r * 0.8, h * 0.225, sz * r * 0.8]}
          mat={detail}
        />
      ))}
      <group position={[0, h * 0.62, 0]} ref={spin("y", 0.9)}>
        <Cyl r={r} len={h * 0.34} at={[0, 0, 0]} mat={body} />
        <Box size={[r * 0.3, h * 0.36, r * 2.02]} at={[0, 0, 0]} mat={detail} />
      </group>
      <Cyl r={r} r2={r * 0.25} len={h * 0.16} at={[0, h * 0.87, 0]} mat={body} />
      <Box size={[L * 0.2, h * 0.3, W * 0.2]} at={[L * 0.38, h * 0.15, 0]} mat={detail} />
    </>
  );
}

function Packer({ L, W, h, body, detail }: ModelProps) {
  return (
    <>
      <Box size={[L * 0.42, h * 0.78, W * 0.78]} at={[-L * 0.26, h * 0.39, 0]} mat={body} />
      <Cyl r={0.1} r2={W * 0.32} len={h * 0.2} at={[-L * 0.26, h * 0.88, 0]} mat={detail} />
      <Box size={[L * 0.56, h * 0.06, W * 0.32]} at={[L * 0.2, h * 0.3, 0]} mat={detail} />
      {[0.08, 0.26, 0.42].map((x) => (
        <Box key={x} size={[L * 0.1, h * 0.12, W * 0.24]} at={[L * x, h * 0.39, 0]} mat={body} />
      ))}
      {[-0.45, 0.45].map((x) => (
        <Box key={x} size={[0.12, h * 0.3, W * 0.3]} at={[L * x * 0.98 + L * 0.2, h * 0.15, 0]} mat={detail} />
      ))}
    </>
  );
}

function Palletizer({ L, W, h, body, detail, spin }: ModelProps) {
  const posts: [number, number][] = [
    [-0.48, -0.48],
    [0.48, -0.48],
    [-0.48, 0.48],
    [0.48, 0.48],
    [0, -0.48],
    [0, 0.48],
  ];
  return (
    <>
      {posts.map(([x, z]) => (
        <Box key={`${x}${z}`} size={[0.1, h * 0.55, 0.1]} at={[L * x, h * 0.275, W * z]} mat={detail} />
      ))}
      {[-0.48, 0.48].map((z) => (
        <Box key={z} size={[L * 0.96, 0.06, 0.06]} at={[0, h * 0.55, W * z]} mat={detail} />
      ))}
      <Cyl r={Math.min(L, W) * 0.08} len={h * 0.25} at={[0, h * 0.125, 0]} mat={body} />
      <group position={[0, h * 0.25, 0]} ref={spin("y", 0.6)}>
        <Box size={[0.4, h * 0.5, 0.4]} at={[0, h * 0.25, 0]} mat={body} rot={[0, 0, -0.25]} />
        <Box size={[L * 0.3, 0.3, 0.3]} at={[L * 0.14, h * 0.5, 0]} mat={body} />
        <Box size={[0.5, 0.25, 0.5]} at={[L * 0.29, h * 0.42, 0]} mat={detail} />
      </group>
      <Box size={[L * 0.22, h * 0.35, W * 0.22]} at={[-L * 0.28, h * 0.175, -W * 0.2]} mat={detail} />
      <Box size={[L * 0.22, h * 0.2, W * 0.22]} at={[-L * 0.28, h * 0.1, W * 0.22]} mat={body} />
    </>
  );
}

function Silo({ L, W, h, body, detail }: ModelProps) {
  const r = Math.min(L, W) / 2;
  const cone = Math.min(h * 0.25, r * 1.2);
  const legH = h * 0.18;
  return (
    <>
      {[0, 1, 2, 3].map((i) => {
        const a = (i * Math.PI) / 2 + Math.PI / 4;
        return (
          <Box
            key={i}
            size={[0.18, legH + cone * 0.5, 0.18]}
            at={[Math.cos(a) * r * 0.75, (legH + cone * 0.5) / 2, Math.sin(a) * r * 0.75]}
            mat={detail}
          />
        );
      })}
      <Cyl r={r * 0.12} r2={r} len={cone} at={[0, legH + cone / 2, 0]} mat={body} />
      <Cyl r={r} len={h - legH - cone - r * 0.25} at={[0, legH + cone + (h - legH - cone - r * 0.25) / 2, 0]} mat={body} />
      <Cyl r={r} r2={r * 0.15} len={r * 0.25} at={[0, h - r * 0.125, 0]} mat={detail} />
    </>
  );
}

function Warehouse({ L, W, h, body, detail }: ModelProps) {
  const rows = Math.max(2, Math.round(W / 4));
  return (
    <>
      {Array.from({ length: rows }, (_, i) => {
        const z = -W / 2 + (W / rows) * (i + 0.5);
        return (
          <group key={i} position={[0, 0, z]}>
            <Box size={[L * 0.94, h * 0.9, (W / rows) * 0.45]} at={[0, h * 0.45, 0]} mat={i % 2 ? body : detail} />
          </group>
        );
      })}
    </>
  );
}

function Power({ L, W, h, body, detail }: ModelProps) {
  return (
    <>
      <Box size={[L * 0.55, h * 0.8, W * 0.8]} at={[-L * 0.18, h * 0.4, 0]} mat={body} />
      {Array.from({ length: 6 }, (_, i) => (
        <Box key={i} size={[0.06, h * 0.6, W * 0.7]} at={[L * 0.14 + i * L * 0.05, h * 0.35, 0]} mat={detail} />
      ))}
      <Box size={[L * 0.5, h * 0.08, W * 0.9]} at={[-L * 0.18, h * 0.84, 0]} mat={detail} />
    </>
  );
}

function Heat({ L, W, h, body, detail }: ModelProps) {
  const r = Math.min(W * 0.4, h * 0.38);
  return (
    <>
      <Cyl r={r} len={L * 0.7} at={[-L * 0.1, r + 0.2, 0]} rot={[0, 0, HALF_PI]} mat={body} />
      <Box size={[L * 0.7, 0.2, W * 0.7]} at={[-L * 0.1, 0.1, 0]} mat={detail} />
      <Cyl r={r * 0.22} len={h * 2.2} at={[L * 0.36, h * 1.1, 0]} mat={detail} />
      <Box size={[L * 0.16, h * 0.7, W * 0.6]} at={[L * 0.36, h * 0.35, 0]} mat={body} />
    </>
  );
}

function Air({ L, W, h, body, detail }: ModelProps) {
  const r = Math.min(W * 0.32, h * 0.35);
  return (
    <>
      <Box size={[L * 0.45, h * 0.85, W * 0.8]} at={[-L * 0.25, h * 0.425, 0]} mat={body} />
      <Cyl r={r} len={L * 0.45} at={[L * 0.24, r + 0.3, 0]} rot={[0, 0, HALF_PI]} mat={detail} />
    </>
  );
}

function Extraction({ L, W, h, body, detail }: ModelProps) {
  return (
    <>
      <Box size={[L * 0.6, h * 0.6, W * 0.8]} at={[-L * 0.12, h * 0.5, 0]} mat={body} />
      <Cyl r={0.15} r2={W * 0.38} len={h * 0.2} at={[-L * 0.12, h * 0.1, 0]} mat={detail} />
      <Cyl r={W * 0.16} len={h * 0.85} at={[L * 0.32, h * 0.425, 0]} mat={detail} />
      <Box size={[L * 0.45, W * 0.18, W * 0.18]} at={[L * 0.1, h * 0.88, 0]} mat={detail} />
    </>
  );
}

function Lab({ L, W, h, body, detail }: ModelProps) {
  return (
    <>
      <Box size={[L * 0.9, h * 0.5, W * 0.85]} at={[0, h * 0.25, 0]} mat={detail} />
      <Box size={[L * 0.45, h * 0.45, W * 0.6]} at={[-L * 0.12, h * 0.725, 0]} mat={body} />
    </>
  );
}

function Cabinet({ L, W, h, body, detail }: ModelProps) {
  return (
    <>
      <Box size={[L * 0.92, h * 0.94, W * 0.9]} at={[0, h * 0.47, 0]} mat={body} />
      <Box size={[L * 0.94, h * 0.06, W * 0.92]} at={[0, h * 0.97, 0]} mat={detail} />
    </>
  );
}

const MODELS: Record<ModelKind, (p: ModelProps) => ReactNode> = {
  cleaner: Cleaner,
  grinder: Grinder,
  steeping: Steeping,
  pelleting: Pelleting,
  coater: Coater,
  packer: Packer,
  palletizer: Palletizer,
  silo: Silo,
  warehouse: Warehouse,
  power: Power,
  heat: Heat,
  air: Air,
  extraction: Extraction,
  lab: Lab,
  cabinet: Cabinet,
};

export function Model({ kind, ...props }: ModelProps & { kind: ModelKind }) {
  const Component = MODELS[kind];
  return <Component {...props} />;
}
