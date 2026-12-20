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

function anchor(key: string, layout: SceneLayout): [number, number, number] | null {
  const [kind, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  if (kind === "zone") {
    const z = layout.zones.find((x) => x.element.id === id);
    return z ? [z.rect.x - z.rect.w / 2 + 1.5, 0.4, z.rect.z + z.rect.d / 2 - 1.5] : null;
  }
  const box = layout.items.get(id);
  return box ? [box.x, box.h + 1.4, box.z] : null;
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
  const elements = manifest.elements.filter(
    (e): e is PlacedElement => tagged.includes(e.id) && e.kind !== "building" && e.kind !== "zone",
  );
  return (
    <div className={styles.labels} aria-hidden>
      {layout.zones.map((z) => (
        <div key={z.element.id} ref={register(`zone:${z.element.id}`)} className={styles.anchor}>
          <div className={styles.zoneLabel}>
            <span>{zoneName(z.element, layout.zones.map((x) => x.element))}</span>
            <span className="mono">{num(z.element.area_m2)} m²</span>
          </div>
        </div>
      ))}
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
