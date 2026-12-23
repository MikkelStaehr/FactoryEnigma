"use client";

import { type ThreeEvent, useFrame } from "@react-three/fiber";
import { easing } from "maath";
import { memo, useCallback, useMemo, useRef } from "react";
import {
  BoxGeometry,
  BufferGeometry,
  Color,
  EdgesGeometry,
  Float32BufferAttribute,
  type Group,
  LineBasicMaterial,
  type Mesh,
  MeshStandardMaterial,
  type Object3D,
} from "three";

import type { VisualStatus } from "@/lib/labels";
import type { PlacedBox } from "@/lib/layout";
import { LOOK } from "@/lib/status";

import { Model, modelKind, type Spin } from "./models";

const ACCENT = "#e2793a";
const SMOOTH = 0.28; // seconds to (most of) a new status

interface Spinner {
  obj: Object3D;
  axis: "x" | "y" | "z";
  speed: number;
}

function darker(hex: string, k: number): Color {
  return new Color(hex).multiplyScalar(k);
}

/** A frame of vertical and horizontal lines around the element (installation). */
function scaffoldGeometry(w: number, d: number, h: number): BufferGeometry {
  const pad = 0.5;
  const x = w / 2 + pad;
  const z = d / 2 + pad;
  const top = h + 0.4;
  const pts: number[] = [];
  const line = (a: number[], b: number[]) => pts.push(...a, ...b);
  const nx = Math.max(1, Math.round((2 * x) / 3));
  const nz = Math.max(1, Math.round((2 * z) / 3));
  for (let i = 0; i <= nx; i++) {
    const px = -x + (2 * x * i) / nx;
    line([px, 0, -z], [px, top, -z]);
    line([px, 0, z], [px, top, z]);
  }
  for (let i = 0; i <= nz; i++) {
    const pz = -z + (2 * z * i) / nz;
    line([-x, 0, pz], [-x, top, pz]);
    line([x, 0, pz], [x, top, pz]);
  }
  const levels = Math.max(1, Math.round(top / 2));
  for (let l = 1; l <= levels; l++) {
    const y = (top * l) / levels;
    line([-x, y, -z], [x, y, -z]);
    line([x, y, -z], [x, y, z]);
    line([x, y, z], [-x, y, z]);
    line([-x, y, z], [-x, y, -z]);
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new Float32BufferAttribute(pts, 3));
  return g;
}

export interface PlantElementProps {
  box: PlacedBox;
  status: VisualStatus;
  /** Base colour: the element's line, legacy patina or neutral. */
  tone: string;
  bottleneck: boolean;
  selected: boolean;
  hovered: boolean;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  /** Double-click: zoom into the element's zone. */
  onZoom: (zoneId: string) => void;
}

function PlantElementImpl({
  box,
  status,
  tone: toneHex,
  bottleneck,
  selected,
  hovered,
  onHover,
  onSelect,
  onZoom,
}: PlantElementProps) {
  const look = LOOK[status];
  const group = useRef<Group>(null);
  const spinners = useRef(new Map<string, Spinner>());
  const casting = useRef(true);

  const turned = box.d > box.w; // build along the long axis, then turn
  const L = Math.max(box.w, box.d);
  const W = Math.min(box.w, box.d);
  const h = box.h;
  const kind = modelKind(box.element);

  const mats = useMemo(() => {
    const body = new MeshStandardMaterial({
      color: toneHex,
      roughness: 0.82,
      metalness: 0.02,
      transparent: true,
      opacity: 0,
    });
    const detail = new MeshStandardMaterial({
      color: darker(toneHex, 0.72),
      roughness: 0.85,
      metalness: 0.02,
      transparent: true,
      opacity: 0,
    });
    // One outline per element: thin and dark for a ghost, orange when highlighted.
    const edges = new LineBasicMaterial({ color: darker(toneHex, 0.6), transparent: true, opacity: 0 });
    const crate = new MeshStandardMaterial({
      color: "#6f675b",
      roughness: 0.95,
      transparent: true,
      opacity: 0,
    });
    const strap = new MeshStandardMaterial({ color: "#3f3a33", transparent: true, opacity: 0 });
    const scaffold = new LineBasicMaterial({ color: "#8f887c", transparent: true, opacity: 0 });
    const lamp = new MeshStandardMaterial({
      color: "#2b2926",
      emissive: "#000000",
      transparent: true,
      opacity: 0,
    });
    return { body, detail, edges, crate, strap, scaffold, lamp };
    // Materials live as long as the element; their values are damped every frame.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const geo = useMemo(() => {
    const bbox = new BoxGeometry(box.w, h, box.d);
    bbox.translate(0, h / 2, 0);
    return { edges: new EdgesGeometry(bbox), scaffold: scaffoldGeometry(box.w, box.d, h) };
  }, [box.w, box.d, h]);

  // Moving parts register themselves (pans, drums, the robot) and turn while running.
  const spin: Spin = useCallback(
    (axis, speed) => (obj) => {
      if (obj) spinners.current.set(obj.uuid, { obj, axis, speed });
    },
    [],
  );

  const tone = useMemo(() => new Color(toneHex).multiplyScalar(look.bright), [toneHex, look.bright]);
  const toneDetail = useMemo(() => darker(toneHex, 0.72 * look.bright), [toneHex, look.bright]);
  const edgeTone = useMemo(() => darker(toneHex, 0.6), [toneHex]);
  const accent = useMemo(() => new Color(ACCENT), []);
  const highlight = (selected || bottleneck) && status !== "absent";

  useFrame((state, dt) => {
    const m = mats;
    easing.damp(m.body, "opacity", look.body, SMOOTH, dt);
    easing.damp(m.detail, "opacity", look.body, SMOOTH, dt);
    easing.dampC(m.body.color, tone, SMOOTH, dt);
    easing.dampC(m.detail.color, toneDetail, SMOOTH, dt);
    const edgeTarget = highlight
      ? selected
        ? 0.9
        : 0.7
      : Math.max(look.edges, hovered && look.body < 0.5 && look.edges > 0 ? 0.45 : 0);
    easing.damp(m.edges, "opacity", edgeTarget, SMOOTH, dt);
    easing.dampC(m.edges.color, highlight ? accent : edgeTone, SMOOTH, dt);
    easing.damp(m.crate, "opacity", look.crate, SMOOTH, dt);
    easing.damp(m.strap, "opacity", look.crate, SMOOTH, dt);
    easing.damp(m.scaffold, "opacity", look.scaffold * 0.5, SMOOTH, dt);
    easing.damp(m.lamp, "opacity", look.lamp === "none" ? 0 : 1, SMOOTH, dt);
    if (look.lamp === "fault") {
      const pulse = 0.35 + 0.35 * Math.sin(state.clock.elapsedTime * 2.4);
      m.lamp.color.set("#b4533f");
      m.lamp.emissive.set("#b4533f").multiplyScalar(pulse);
    } else {
      m.lamp.color.set("#2b2926");
      m.lamp.emissive.set("#000000");
    }
    // Hovered: lift the tone a little.
    if (hovered && look.body > 0.5) m.body.color.offsetHSL(0, 0, 0.04);

    for (const mat of [m.body, m.detail, m.crate, m.strap]) {
      mat.depthWrite = mat.opacity > 0.97;
      mat.visible = mat.opacity > 0.01;
    }
    for (const mat of [m.edges, m.scaffold, m.lamp]) mat.visible = mat.opacity > 0.01;

    const g = group.current;
    if (g) {
      easing.damp(g.position, "y", box.y - look.sink * box.scale, 0.6, dt);
      g.visible = m.body.visible || m.edges.visible || m.crate.visible || m.scaffold.visible;
      // Only (nearly) solid equipment casts shadows; a ghost must not.
      const cast = m.body.opacity > 0.9;
      if (cast !== casting.current) {
        casting.current = cast;
        g.traverse((o) => {
          const mesh = o as Mesh;
          if (mesh.isMesh && (mesh.material === m.body || mesh.material === m.detail)) {
            mesh.castShadow = cast;
          }
        });
      }
    }
    if (look.motion) {
      for (const s of spinners.current.values()) s.obj.rotation[s.axis] += s.speed * dt;
    }
  });

  const crateH = Math.min(h, 2.8);
  const lampAt: [number, number, number] = [box.w / 2 - 0.3 * box.scale, h + 0.35 * box.scale, box.d / 2 - 0.3 * box.scale];

  return (
    <group
      ref={group}
      position={[box.x, box.y, box.z]}
      onPointerOver={(e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation();
        onHover(box.id);
      }}
      onPointerOut={() => onHover(null)}
      onClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        onSelect(box.id);
      }}
      onDoubleClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        if (box.zoneId) onZoom(box.zoneId);
      }}
    >
      <group rotation={[0, turned ? Math.PI / 2 : 0, 0]}>
        <Model kind={kind} L={L} W={W} h={h} body={mats.body} detail={mats.detail} spin={spin} />
      </group>
      <lineSegments geometry={geo.edges} material={mats.edges} />
      <lineSegments geometry={geo.scaffold} material={mats.scaffold} />
      {/* Delivered, waiting for installation: a packed crate on its place */}
      <mesh position={[0, crateH / 2, 0]} material={mats.crate} castShadow receiveShadow>
        <boxGeometry args={[box.w * 0.96, crateH, box.d * 0.96]} />
      </mesh>
      {[-0.25, 0.25].map((k) => (
        <mesh key={k} position={[box.w * k, crateH / 2, 0]} material={mats.strap}>
          <boxGeometry args={[0.12, crateH + 0.02, box.d * 0.97]} />
        </mesh>
      ))}
      <mesh position={lampAt} material={mats.lamp} scale={box.scale}>
        <sphereGeometry args={[0.32, 16, 12]} />
      </mesh>
    </group>
  );
}

const PlantElement = memo(PlantElementImpl);
export default PlantElement;
