"use client";

import {
  Environment,
  Lightformer,
  OrbitControls,
  PerformanceMonitor,
  PerspectiveCamera,
} from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import {
  EffectComposer,
  N8AO,
  SMAA,
  TiltShift2,
  ToneMapping,
  Vignette,
} from "@react-three/postprocessing";
import { easing } from "maath";
import { ToneMappingMode } from "postprocessing";
import { type Ref, useEffect, useMemo, useRef, useState } from "react";
import type { PerspectiveCamera as Camera, Vector3 } from "three";

import {
  FILL,
  type Framing,
  fitView,
  framePoints,
  freeArea,
  freeNdc,
  type Pose,
  VIEW_DIRECTION,
} from "@/lib/camera";
import { flowSegments, stagePorts } from "@/lib/flow";
import type { SceneLayout } from "@/lib/layout";
import { elementTone, lineNumbers, TONE_COLOR } from "@/lib/lines";
import { visualStatus } from "@/lib/status";
import { useView, useViewStore } from "@/lib/store";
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
  minDistance: number;
  maxDistance: number;
  update: () => void;
  addEventListener: (type: "start", listener: () => void) => void;
  removeEventListener: (type: "start", listener: () => void) => void;
}

declare global {
  interface Window {
    __ubsReady?: number;
    /** What the last frame drew (the screenshot and timing scripts read it). */
    __ubsStats?: { calls: number; triangles: number; programs: number; dpr: number };
  }
}

/** The pixel ratio: it starts at 1, so the first frames are cheap, and goes up to at
 * most 1.5 (the post-processing runs at full resolution) when the frame rate allows;
 * back to 1 when it drops (a laptop's integrated GPU). */
const MAX_DPR = 1.5;

/** Is the element the equipment that set the round's bottleneck (a process machine or
 * the legacy line, not a sensor or gateway on the line)? */
function isBottleneck(e: PlacedElement, data: RoundFile | undefined): boolean {
  const stage = data?.report.bottleneck;
  if (!stage || !data) return false;
  const step = data.report.steps.find((s) => s.stage === stage);
  if (e.kind === "legacy") return e.stage === stage && step?.equipment === "legacy";
  if (e.kind === "machine") return e.category === "process" && e.stage === stage && step?.equipment === "new";
  return false;
}

/** The shadow map is drawn only while something changes (a new round, its statuses
 * easing in), not every frame: the plant stands still between rounds. */
function ShadowUpdater({ round }: { round: number }) {
  const until = useRef(0);
  useEffect(() => {
    until.current = performance.now() + 2000; // the statuses ease in over about a second
  }, [round]);
  useFrame(({ gl }) => {
    gl.shadowMap.autoUpdate = false;
    if (performance.now() < until.current) gl.shadowMap.needsUpdate = true;
  });
  return null;
}

/** Counts what each frame draws, for the timing script (window.__ubsStats). */
function StatsProbe() {
  useFrame(({ gl }) => {
    gl.info.autoReset = false; // count every pass of the frame, not only the last
    window.__ubsStats = {
      calls: gl.info.render.calls,
      triangles: gl.info.render.triangles,
      programs: gl.info.programs?.length ?? 0,
      dpr: gl.getPixelRatio(),
    };
    gl.info.reset();
  });
  return null;
}

/** Point the orbit controls at a pose. */
function place(camera: Camera, controls: Controls, pose: Pose) {
  controls.target.copy(pose.target);
  camera.position.copy(pose.position);
  controls.update();
}

/** Zoom limits: in to a single machine, out to a little beyond the whole plot. */
function limit(controls: Controls, plotDist: number) {
  controls.minDistance = 12;
  controls.maxDistance = plotDist * 2.2;
}

/** One frame of a camera move; true once it has arrived. */
function glide(camera: Camera, controls: Controls, goal: Pose, dt: number): boolean {
  easing.damp3(controls.target, goal.target, 0.32, dt);
  easing.damp3(camera.position, goal.position, 0.32, dt);
  const done =
    controls.target.distanceTo(goal.target) < 0.02 && camera.position.distanceTo(goal.position) < 0.02;
  if (done) {
    controls.target.copy(goal.target);
    camera.position.copy(goal.position);
  }
  controls.update();
  return done;
}

/**
 * The camera. The orbit centre sits in the middle of the free screen (a view offset).
 * The first view frames the hall, or the whole plot; the view buttons switch between
 * them, a double-click zooms into a zone, and Escape goes back to the view before it.
 * Switches glide; a resize reframes at once. The user's own orbit is kept otherwise,
 * and stops a glide.
 */
function CameraRig({ layout }: { layout: SceneLayout }) {
  const camera = useThree((s) => s.camera) as Camera;
  const controls = useThree((s) => s.controls) as unknown as Controls | null;
  const size = useThree((s) => s.size);
  const panelOpen = useView((s) => s.panelOpen);
  const request = useView((s) => s.cameraRequest);
  const store = useViewStore();
  const goal = useRef<Pose | null>(null); // where a glide is going
  const before = useRef<Pose | null>(null); // the pose before the zone zoom
  const handled = useRef(-1); // the last request framed

  useEffect(() => {
    const free = freeArea(size.width, size.height, panelOpen);
    const shiftX = size.width / 2 - (free.left + free.right) / 2;
    const shiftY = size.height / 2 - (free.top + free.bottom) / 2;
    camera.setViewOffset(size.width, size.height, shiftX, shiftY, size.width, size.height);
    camera.updateProjectionMatrix();
  }, [camera, size, panelOpen]);

  useEffect(() => {
    if (!controls) return;
    const stop = () => {
      goal.current = null;
    };
    controls.addEventListener("start", stop);
    return () => controls.removeEventListener("start", stop);
  }, [controls]);

  useEffect(() => {
    if (!controls) return;
    const free = freeNdc(size.width, size.height);
    const fit = (framing: Framing, direction: Vector3, fill: number) => {
      const points = framePoints(layout, framing);
      return points ? fitView(camera, points, direction, fill, free) : null;
    };
    const plot = fit({ kind: "plot" }, VIEW_DIRECTION, FILL.plot)!;
    limit(controls, plot.dist);

    const first = handled.current === -1;
    const isRequest = request.n !== handled.current;
    handled.current = request.n;
    const { view, zoneId } = store.getState();
    const now: Pose = goal.current ?? {
      target: controls.target.clone(),
      position: camera.position.clone(),
    };

    let next: Pose | null = null;
    if (isRequest && request.kind === "back" && before.current) {
      next = before.current;
      before.current = null;
    } else if (zoneId) {
      // Into the zone from where the camera looks now.
      if (isRequest && !before.current) before.current = now;
      next = fit({ kind: "zone", zoneId }, now.position.clone().sub(now.target), FILL.zone);
    } else {
      if (isRequest) before.current = null;
      next = view === "plot" ? plot : fit({ kind: "hall" }, VIEW_DIRECTION, FILL.hall);
    }
    if (!next) return;
    if (first || !isRequest) {
      goal.current = null;
      place(camera, controls, next);
    } else {
      goal.current = next;
    }
  }, [camera, controls, size.width, size.height, layout, request, store]);

  useFrame((_, dt) => {
    if (!goal.current || !controls) return;
    // The damping is exponential, so a long frame (a slow machine) only gets there sooner.
    if (glide(camera, controls, goal.current, dt)) goal.current = null;
  });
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
  const zoomToZone = useView((s) => s.zoomToZone);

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
  const overflowZones = useMemo(() => {
    const zones = new Set<string>();
    for (const e of elements) {
      const box = layout.items.get(e.id);
      if (box?.overflow && box.zoneId && visualStatus(e, data) !== "absent") zones.add(box.zoneId);
    }
    return zones;
  }, [elements, layout, data]);
  const [dpr, setDpr] = useState(1);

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
      dpr={dpr}
      gl={{ antialias: false, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      onPointerMissed={() => select(null)}
    >
      <PerformanceMonitor
        flipflops={2}
        onDecline={() => setDpr(1)}
        onIncline={() => setDpr(Math.min(window.devicePixelRatio || 1, MAX_DPR))}
      />
      <ShadowUpdater round={round} />
      <StatsProbe />
      <color attach="background" args={["#0e0d0c"]} />
      <fog attach="fog" args={["#0e0d0c", 380, 900]} />
      <PerspectiveCamera makeDefault fov={22} position={[176, 150, 214]} near={5} far={3000} />
      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minPolarAngle={0.25}
        maxPolarAngle={1.25}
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
        shadow-mapSize={[2048, 2048]}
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

      <Site layout={layout} buildingStatus={buildingStatus} overflowZones={overflowZones} />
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
            onZoom={zoomToZone}
          />
        );
      })}
      <SeedFlow segments={segments} />
      <LabelProjector layout={layout} />

      <EffectComposer multisampling={0} enableNormalPass={false}>
        {/* Full-resolution AO (half resolution gave grainy edges) */}
        <N8AO ref={ao} aoRadius={3} distanceFalloff={1} intensity={2} quality="medium" color="#000000" />
        <SMAA />
        {/* Tilt-shift: a sharp band across the middle, softening towards the top and the
            bottom. Two passes (across, then up and down) with dense samples, so thin
            lines are blurred, not doubled or grainy. */}
        <TiltShift2 blur={0.035} taper={0.75} start={[0, 0.5]} end={[1, 0.5]} direction={[1, 0]} samples={10} />
        <TiltShift2 blur={0.035} taper={0.75} start={[0, 0.5]} end={[1, 0.5]} direction={[0, 1]} samples={10} />
        <Vignette offset={0.3} darkness={0.5} />
        <ToneMapping mode={ToneMappingMode.AGX} />
      </EffectComposer>
      <ReadySignal round={round} loaded={Boolean(current)} />
    </Canvas>
  );
}
