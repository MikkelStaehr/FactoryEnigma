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
import { useEffect, useMemo, useRef } from "react";
import type { PerspectiveCamera as Camera } from "three";

import { flowSegments, stageAnchors } from "@/lib/flow";
import type { SceneLayout } from "@/lib/layout";
import { visualStatus } from "@/lib/status";
import { useView } from "@/lib/store";
import type { BuildingStatus, Manifest, PlacedElement, RoundFile } from "@/lib/types";

import { LabelProjector } from "./Labels";
import PlantElement from "./PlantElement";
import SeedFlow from "./SeedFlow";
import Site from "./Site";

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

/** Keep the plant centred in the part of the screen the panels leave free. */
function ViewOffset() {
  const camera = useThree((s) => s.camera) as Camera;
  const size = useThree((s) => s.size);
  const panelOpen = useView((s) => s.panelOpen);
  useEffect(() => {
    const shiftX = panelOpen && size.width > 900 ? 205 : 0;
    camera.setViewOffset(size.width, size.height, shiftX, 34, size.width, size.height);
    camera.updateProjectionMatrix();
  }, [camera, size, panelOpen]);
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
    return flowSegments(data, stageAnchors(layout, data, elements));
  }, [data, layout, elements]);

  const target: [number, number, number] = [4, 0, 2];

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
      <PerspectiveCamera makeDefault fov={22} position={[176, 150, 214]} near={5} far={2000} />
      <OrbitControls
        makeDefault
        target={target}
        enableDamping
        dampingFactor={0.08}
        minPolarAngle={0.25}
        maxPolarAngle={1.25}
        minDistance={50}
        maxDistance={700}
        screenSpacePanning
      />
      <ViewOffset />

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
        <N8AO halfRes aoRadius={4} distanceFalloff={1.2} intensity={2.4} quality="medium" color="#000000" />
        <SMAA />
        <TiltShift2 blur={0.09} taper={0.6} start={[0.5, 0.0]} end={[0.5, 1.0]} samples={8} />
        <Vignette offset={0.28} darkness={0.55} />
        <ToneMapping mode={ToneMappingMode.AGX} />
      </EffectComposer>
      <ReadySignal round={round} loaded={Boolean(current)} />
    </Canvas>
  );
}
