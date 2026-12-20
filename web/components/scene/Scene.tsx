"use client";

import { Environment, Lightformer, OrbitControls, PerspectiveCamera } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import {
  EffectComposer,
  N8AO,
  SMAA,
  TiltShift2,
  ToneMapping,
  Vignette,
} from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import { type Ref, useEffect, useMemo, useRef } from "react";
import { type PerspectiveCamera as Camera, Vector3 } from "three";

import { flowSegments, stagePorts } from "@/lib/flow";
import type { SceneLayout } from "@/lib/layout";
import { elementTone, lineNumbers, TONE_COLOR } from "@/lib/lines";
import { visualStatus } from "@/lib/status";
import { useView } from "@/lib/store";
import type { BuildingStatus, Manifest, PlacedElement, RoundFile } from "@/lib/types";

import { LabelProjector } from "./Labels";
import PlantElement from "./PlantElement";
import SeedFlow from "./SeedFlow";
import Site from "./Site";

/** The AO pass behind <N8AO> (its type comes from n8ao, not a direct dependency). */
type AOPass = Parameters<typeof N8AO>[0]["ref"] extends Ref<infer T> | undefined ? T : never;

/** The parts of drei's OrbitControls the camera rig uses. */
interface Controls {
  target: Vector3;
  maxDistance: number;
  update: () => void;
}

declare global {
  interface Window {
    __ubsReady?: number;
  }
}

/** Is the element the equipment that set the round's bottleneck? */
function isBottleneck(e: PlacedElement, data: RoundFile | undefined): boolean {
  const stage = data?.report.bottleneck;
  if (!stage || !data) return false;
  const step = data.report.steps.find((s) => s.stage === stage);
  if (e.kind === "legacy") return e.stage === stage && step?.equipment === "legacy";
  if (e.kind === "machine") return e.stage === stage && step?.equipment === "new";
  return false;
}

// The screen the panels leave free (CSS px): the side panel on the right, the timeline
// at the bottom, the title at the top left. Matches the panel and timeline CSS.
const FREE = { left: 16, top: 72, right: 392, bottom: 110 };
// Isometric-like, from the front right: 25 degrees round from the front, 40 degrees up,
// so the plot's long side runs across the screen and fills the free area.
const VIEW_AZIMUTH = (25 * Math.PI) / 180;
const VIEW_ELEVATION = (40 * Math.PI) / 180;
const VIEW_DIRECTION = new Vector3(
  Math.sin(VIEW_AZIMUTH) * Math.cos(VIEW_ELEVATION),
  Math.sin(VIEW_ELEVATION),
  Math.cos(VIEW_AZIMUTH) * Math.cos(VIEW_ELEVATION),
);
const FIT_MARGIN = 0.05;

/** Point the orbit controls at the framed view (and let the user zoom out a little). */
function aim(controls: Controls, target: Vector3, dist: number) {
  controls.target.copy(target);
  controls.maxDistance = dist * 2.2;
  controls.update();
}

function freeArea(width: number, height: number, panelOpen: boolean) {
  const right = panelOpen && width > 900 ? FREE.right : FREE.left;
  return { left: FREE.left, right: width - right, top: FREE.top, bottom: height - FREE.bottom };
}

/**
 * The camera: the orbit centre sits in the middle of the free screen (a view offset),
 * and the first view, and every resize, frames the whole plot with a little air.
 */
function CameraRig({ layout }: { layout: SceneLayout }) {
  const camera = useThree((s) => s.camera) as Camera;
  const controls = useThree((s) => s.controls) as unknown as Controls | null;
  const size = useThree((s) => s.size);
  const panelOpen = useView((s) => s.panelOpen);

  useEffect(() => {
    const free = freeArea(size.width, size.height, panelOpen);
    const shiftX = size.width / 2 - (free.left + free.right) / 2;
    const shiftY = size.height / 2 - (free.top + free.bottom) / 2;
    camera.setViewOffset(size.width, size.height, shiftX, shiftY, size.width, size.height);
    camera.updateProjectionMatrix();
  }, [camera, size, panelOpen]);

  useEffect(() => {
    if (!controls) return;
    const free = freeArea(size.width, size.height, true);
    const fx = (free.right - free.left) / size.width; // half-size of the free area in NDC
    const fy = (free.bottom - free.top) / size.height;
    const cx = (free.left + free.right) / size.width - 1; // its centre in NDC
    const cy = 1 - (free.top + free.bottom) / size.height;
    const { w, d } = layout.plot;
    const points: Vector3[] = [];
    for (const x of [-w / 2, w / 2]) for (const z of [-d / 2, d / 2]) points.push(new Vector3(x, 0, z));
    for (const b of layout.buildings) {
      for (const sx of [-1, 1]) {
        for (const sz of [-1, 1]) {
          points.push(new Vector3(b.rect.x + (sx * b.rect.w) / 2, b.height, b.rect.z + (sz * b.rect.d) / 2));
        }
      }
    }
    const target = new Vector3(0, 0, 0);
    let dist = Math.max(w, d) * 1.6;
    const right = new Vector3();
    const up = new Vector3();
    const p = new Vector3();
    const tanHalf = Math.tan((camera.fov * Math.PI) / 360);
    for (let i = 0; i < 12; i++) {
      camera.position.copy(target).addScaledVector(VIEW_DIRECTION, dist);
      camera.lookAt(target);
      camera.updateMatrixWorld();
      let minX = Infinity;
      let maxX = -Infinity;
      let minY = Infinity;
      let maxY = -Infinity;
      for (const q of points) {
        p.copy(q).project(camera);
        minX = Math.min(minX, p.x);
        maxX = Math.max(maxX, p.x);
        minY = Math.min(minY, p.y);
        maxY = Math.max(maxY, p.y);
      }
      // Move the plot's centre to the free area's centre, then scale it to fill it.
      const halfH = dist * tanHalf;
      const halfW = halfH * camera.aspect;
      right.setFromMatrixColumn(camera.matrixWorld, 0);
      up.setFromMatrixColumn(camera.matrixWorld, 1);
      target.addScaledVector(right, ((minX + maxX) / 2 - cx) * halfW);
      target.addScaledVector(up, ((minY + maxY) / 2 - cy) * halfH);
      const scale = Math.max((maxX - minX) / 2 / (fx * (1 - FIT_MARGIN)), (maxY - minY) / 2 / (fy * (1 - FIT_MARGIN)));
      dist *= scale;
    }
    camera.position.copy(target).addScaledVector(VIEW_DIRECTION, dist);
    aim(controls, target, dist);
    // Framing only on load and resize; the user's own orbit is kept otherwise.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [controls, size.width, size.height, layout]);
  return null;
}

/** Tell the screenshot script when the round is drawn and has settled. */
function ReadySignal({ round, loaded }: { round: number; loaded: boolean }) {
  const frames = useRef(0);
  useEffect(() => {
    frames.current = 0;
  }, [round, loaded]);
  useFrame(() => {
    if (!loaded) return;
    frames.current += 1;
    if (frames.current === 90) {
      window.__ubsReady = round;
      document.documentElement.dataset.ready = String(round);
    }
  });
  return null;
}

function nearestLoaded(rounds: Record<number, RoundFile>, round: number): RoundFile | undefined {
  let best: RoundFile | undefined;
  for (const d of Object.values(rounds)) {
    if (!best || Math.abs(d.round - round) < Math.abs(best.round - round)) best = d;
  }
  return best;
}

export default function Scene({ manifest, layout }: { manifest: Manifest; layout: SceneLayout }) {
  const round = useView((s) => s.round);
  const current = useView((s) => s.rounds[s.round]);
  const selectedId = useView((s) => s.selectedId);
  const hoveredId = useView((s) => s.hoveredId);
  const select = useView((s) => s.select);
  const hover = useView((s) => s.hover);

  // While a round loads, show the nearest loaded one.
  const data = useView((s) => s.rounds[s.round] ?? nearestLoaded(s.rounds, s.round));

  const elements = useMemo(
    () =>
      manifest.elements.filter(
        (e): e is PlacedElement =>
          e.kind === "legacy" || e.kind === "machine" || e.kind === "buffer" || e.kind === "utility",
      ),
    [manifest],
  );

  const buildingStatus = useMemo(
    () => new Map<string, BuildingStatus>(data?.derived.buildings.map((b) => [b.id, b.status]) ?? []),
    [data],
  );

  const segments = useMemo(() => {
    if (!data) return [];
    return flowSegments(layout, data, stagePorts(layout, data, elements));
  }, [data, layout, elements]);

  const lines = useMemo(() => lineNumbers(data), [data]);
  const ao = useRef<AOPass>(null);
  useEffect(() => {
    // Ambient occlusion must not darken through ghosts (transparent equipment).
    if (ao.current) ao.current.configuration.transparencyAware = true;
  });

  return (
    <Canvas
      shadows="percentage"
      flat
      dpr={[1, 2]}
      gl={{ antialias: false, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      onPointerMissed={() => select(null)}
    >
      <color attach="background" args={["#0e0d0c"]} />
      <fog attach="fog" args={["#0e0d0c", 380, 900]} />
      <PerspectiveCamera makeDefault fov={22} position={[176, 150, 214]} near={5} far={3000} />
      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minPolarAngle={0.25}
        maxPolarAngle={1.25}
        minDistance={50}
        maxDistance={900}
        screenSpacePanning
      />
      <CameraRig layout={layout} />

      <hemisphereLight args={["#f4ecdf", "#1b1916", 0.55]} />
      <ambientLight intensity={0.12} />
      <directionalLight
        castShadow
        position={[-90, 150, 70]}
        intensity={1.9}
        color="#fff4e6"
        shadow-mapSize={[4096, 4096]}
        shadow-bias={-0.0003}
        shadow-normalBias={0.04}
        shadow-radius={6}
        shadow-camera-left={-120}
        shadow-camera-right={120}
        shadow-camera-top={100}
        shadow-camera-bottom={-100}
        shadow-camera-near={10}
        shadow-camera-far={450}
      />
      <Environment resolution={128} frames={1}>
        <Lightformer form="rect" intensity={1.2} color="#f6efe2" scale={[60, 30, 1]} position={[0, 60, 40]} rotation={[-Math.PI / 2.4, 0, 0]} />
        <Lightformer form="rect" intensity={0.5} color="#d9e0e6" scale={[40, 20, 1]} position={[-60, 20, -40]} rotation={[0, Math.PI / 4, 0]} />
        <Lightformer form="ring" intensity={0.4} color="#f1e4cf" scale={30} position={[60, 30, 0]} rotation={[0, -Math.PI / 2, 0]} />
      </Environment>

      <Site layout={layout} buildingStatus={buildingStatus} />
      {elements.map((e) => {
        const box = layout.items.get(e.id);
        if (!box) return null;
        return (
          <PlantElement
            key={e.id}
            box={box}
            status={visualStatus(e, data)}
            tone={TONE_COLOR[elementTone(e, lines)]}
            bottleneck={isBottleneck(e, data)}
            selected={selectedId === e.id}
            hovered={hoveredId === e.id}
            onHover={hover}
            onSelect={select}
          />
        );
      })}
      <SeedFlow segments={segments} />
      <LabelProjector layout={layout} />

      <EffectComposer multisampling={0} enableNormalPass={false}>
        {/* Full-resolution AO (half resolution gave grainy edges) */}
        <N8AO ref={ao} aoRadius={3} distanceFalloff={1} intensity={2} quality="high" color="#000000" />
        <SMAA />
        {/* Tilt-shift: a sharp band across the middle, softening towards the top and the
            bottom. Two passes (across, then up and down) with dense samples, so thin
            lines are blurred, not doubled or grainy. */}
        <TiltShift2 blur={0.035} taper={0.75} start={[0, 0.5]} end={[1, 0.5]} direction={[1, 0]} samples={16} />
        <TiltShift2 blur={0.035} taper={0.75} start={[0, 0.5]} end={[1, 0.5]} direction={[0, 1]} samples={16} />
        <Vignette offset={0.3} darkness={0.5} />
        <ToneMapping mode={ToneMappingMode.AGX} />
      </EffectComposer>
      <ReadySignal round={round} loaded={Boolean(current)} />
    </Canvas>
  );
}
