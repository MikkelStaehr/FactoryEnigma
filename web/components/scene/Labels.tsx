"use client";

/**
 * Labels in the scene as plain DOM: the layer renders them over the canvas, and the
 * projector (inside the canvas) moves each one to its point in 3D every frame.
 */

import { useFrame } from "@react-three/fiber";
import { useMemo } from "react";
import { Vector3 } from "three";

import { num, STATUS_LABEL, zoneName } from "@/lib/labels";
import type { SceneLayout } from "@/lib/layout";
import { visualStatus } from "@/lib/status";
import { useView } from "@/lib/store";
import type { Manifest, PlacedElement } from "@/lib/types";

import { elementTitle } from "./titles";
import styles from "./scene.module.css";

const nodes = new Map<string, HTMLDivElement>();

function register(key: string) {
  return (node: HTMLDivElement | null) => {
    if (node) nodes.set(key, node);
    else nodes.delete(key);
  };
}

/** Where a label stands: a zone's name in the free corner its layout keeps (no
 * equipment there), or above a small room; the overflow row's caption at the front wall
 * below it; an element's tag above it. */
export function anchor(key: string, layout: SceneLayout): [number, number, number] | null {
  const [kind, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  if (kind === "zone" || kind === "overflow") {
    const z = layout.zones.find((x) => x.element.id === id);
    if (!z) return null;
    const zl = layout.zoneLayouts.get(id);
    if (kind === "overflow") {
      const strip = zl?.overflow;
      return strip ? [strip.x - strip.w / 2, 0.4, z.rect.z + z.rect.d / 2] : null;
    }
    const pad = zl?.labelPad;
    if (pad) return [pad.x - pad.w / 2 + 0.3, 0.4, pad.z + pad.d / 2 - 0.3];
    const height = layout.buildings.find((b) => b.element.id === z.buildingId)?.height ?? 4;
    return [z.rect.x - z.rect.w / 2, height + 0.3, z.rect.z + z.rect.d / 2];
  }
  const box = layout.items.get(id);
  return box ? [box.x, box.y + box.h + 1.4, box.z] : null;
}

/** Inside the canvas: put every label at its projected point. */
export function LabelProjector({ layout }: { layout: SceneLayout }) {
  const v = useMemo(() => new Vector3(), []);
  useFrame(({ camera, size }) => {
    for (const [key, node] of nodes) {
      const p = anchor(key, layout);
      if (!p) continue;
      v.set(p[0], p[1], p[2]).project(camera);
      const x = (v.x * 0.5 + 0.5) * size.width;
      const y = (-v.y * 0.5 + 0.5) * size.height;
      node.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
      node.style.visibility = v.z < 1 ? "visible" : "hidden";
    }
  });
  return null;
}

/** Over the canvas: the zone names and the hovered or selected element's tag. */
export function LabelLayer({ manifest, layout }: { manifest: Manifest; layout: SceneLayout }) {
  const hoveredId = useView((s) => s.hoveredId);
  const selectedId = useView((s) => s.selectedId);
  const data = useView((s) => s.rounds[s.round]);
  const tagged = [...new Set([selectedId, hoveredId].filter((x): x is string => Boolean(x)))];
  const present = new Set(data?.derived.buildings.map((b) => b.id) ?? []);
  const placed = manifest.elements.filter((e): e is PlacedElement => e.kind !== "building" && e.kind !== "zone");
  const noRoom = (zoneId: string) =>
    placed.filter(
      (e) => layout.items.get(e.id)?.overflow && layout.items.get(e.id)?.zoneId === zoneId && !layout.items.get(e.id)?.mountedOn && visualStatus(e, data) !== "absent",
    ).length;
  const full = new Map(
    (manifest.space_warnings ?? []).flatMap((w) => (w.kind === "zone_full" ? [[w.zone_id, w] as const] : [])),
  );
  const elements = manifest.elements.filter(
    (e): e is PlacedElement => tagged.includes(e.id) && e.kind !== "building" && e.kind !== "zone",
  );
  return (
    <div className={styles.labels} aria-hidden>
      {layout.zones
        .filter((z) => present.has(z.buildingId))
        .map((z) => {
          const warn = full.get(z.element.id);
          return (
            <div key={z.element.id} ref={register(`zone:${z.element.id}`)} className={styles.anchor}>
              <div className={styles.zoneLabel}>
                <span>{zoneName(z.element, layout.zones.map((x) => x.element))}</span>
                <span className="mono">
                  {num(z.element.area_m2)} m²
                  {warn && data && data.round >= warn.first_round ? " · for lille" : ""}
                </span>
              </div>
            </div>
          );
        })}
      {layout.zones.map((z) => {
        const n = layout.zoneLayouts.get(z.element.id)?.overflow ? noRoom(z.element.id) : 0;
        if (!n) return null;
        return (
          <div key={`o-${z.element.id}`} ref={register(`overflow:${z.element.id}`)} className={styles.anchor}>
            <div className={styles.overflowLabel}>
              <span>Ingen plads · {n}</span>
              <span>vist formindsket · intet pladstjek i modellen</span>
            </div>
          </div>
        );
      })}
      {elements.map((e) => {
        const status = visualStatus(e, data);
        if (status === "absent") return null;
        return (
          <div key={e.id} ref={register(`el:${e.id}`)} className={styles.anchor}>
            <div className={styles.tag}>
              <span className={styles.tagTitle}>{elementTitle(e, data)}</span>
              <span className={styles.tagStatus}>{STATUS_LABEL[status]}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
