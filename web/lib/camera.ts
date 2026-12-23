/**
 * Camera framing: which points a view must show, and the camera pose that shows them
 * filling a given share of the screen the panels leave free.
 */

import { type PerspectiveCamera, Vector3 } from "three";

import type { SceneLayout } from "./layout";

/** The screen the panels leave free (CSS px): the side panel on the right, the timeline
 * and the view switch above it at the bottom, the title at the top left. Matches the
 * panel, timeline and view switch CSS (the switch's top is 140 px from the bottom). */
export const FREE = { left: 16, top: 72, right: 392, bottom: 150 };

/** Isometric-like, from the front right: 25 degrees round from the front, 40 degrees
 * up, so the plot's long side runs across the screen. */
const VIEW_AZIMUTH = (25 * Math.PI) / 180;
const VIEW_ELEVATION = (40 * Math.PI) / 180;
export const VIEW_DIRECTION = new Vector3(
  Math.sin(VIEW_AZIMUTH) * Math.cos(VIEW_ELEVATION),
  Math.sin(VIEW_ELEVATION),
  Math.cos(VIEW_AZIMUTH) * Math.cos(VIEW_ELEVATION),
);

/** How much of the free screen (its width or its height, whichever binds) a view fills:
 * the hall about 70 %, the whole plot with a little air, a zone a little less. */
export const FILL = { hall: 0.7, plot: 0.95, zone: 0.8 } as const;

export type Framing = { kind: "plot" } | { kind: "hall" } | { kind: "zone"; zoneId: string };

export interface Pose {
  target: Vector3;
  position: Vector3;
}

/** The free screen in CSS px. Narrow screens have the panel over the scene. */
export function freeArea(width: number, height: number, panelOpen: boolean) {
  const right = panelOpen && width > 900 ? FREE.right : FREE.left;
  return { left: FREE.left, right: width - right, top: FREE.top, bottom: height - FREE.bottom };
}

/** The free screen (panel open) in normalised device coordinates: centre and half-size. */
export function freeNdc(width: number, height: number) {
  const free = freeArea(width, height, true);
  return {
    cx: (free.left + free.right) / width - 1,
    cy: 1 - (free.top + free.bottom) / height,
    fx: (free.right - free.left) / width,
    fy: (free.bottom - free.top) / height,
  };
}

function box(points: Vector3[], x: number, z: number, w: number, d: number, top: number) {
  for (const y of [0, top]) {
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) points.push(new Vector3(x + (sx * w) / 2, y, z + (sz * d) / 2));
  }
}

/** The points a view must show: the plot's corners (and the buildings' tops); the hall,
 * which is the buildings and everything that stands in the plant in any round of the
 * run (the yard too), so the view is the same in every round; or one zone up to its
 * tallest element. Null for a zone not in the layout. */
export function framePoints(layout: SceneLayout, framing: Framing): Vector3[] | null {
  const points: Vector3[] = [];
  if (framing.kind === "zone") {
    const zone = layout.zones.find((z) => z.element.id === framing.zoneId);
    if (!zone) return null;
    let top = 2;
    for (const item of layout.items.values()) if (item.zoneId === framing.zoneId) top = Math.max(top, item.h);
    box(points, zone.rect.x, zone.rect.z, zone.rect.w, zone.rect.d, top);
    return points;
  }
  if (framing.kind === "hall" && layout.buildings.length > 0) {
    for (const b of layout.buildings) box(points, b.rect.x, b.rect.z, b.rect.w, b.rect.d, b.height);
    for (const item of layout.items.values()) box(points, item.x, item.z, item.w, item.d, item.y + item.h);
    return points;
  }
  box(points, 0, 0, layout.plot.w, layout.plot.d, 0);
  for (const b of layout.buildings) box(points, b.rect.x, b.rect.z, b.rect.w, b.rect.d, b.height);
  return points;
}

/**
 * The pose that looks along `direction` and shows the points centred in the free
 * screen, filling `fill` of it in the binding dimension. The camera's projection (with
 * its view offset) is used as it is; the camera itself is not moved.
 */
export function fitView(
  camera: PerspectiveCamera,
  points: Vector3[],
  direction: Vector3,
  fill: number,
  free: ReturnType<typeof freeNdc>,
): Pose & { dist: number } {
  const probe = camera.clone();
  const dir = direction.clone().normalize();
  const target = new Vector3();
  for (const q of points) target.add(q);
  target.divideScalar(Math.max(points.length, 1));
  let span = 1;
  for (const q of points) span = Math.max(span, q.distanceTo(target));
  const tanHalf = Math.tan((probe.fov * Math.PI) / 360);
  let dist = (span / tanHalf) * 2; // far enough that every point is in front
  const right = new Vector3();
  const up = new Vector3();
  const p = new Vector3();
  for (let i = 0; i < 16; i++) {
    probe.position.copy(target).addScaledVector(dir, dist);
    probe.lookAt(target);
    probe.updateMatrixWorld();
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const q of points) {
      p.copy(q).project(probe);
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y);
    }
    // Move the points' centre to the free area's centre, then scale them to fill it.
    const halfH = dist * tanHalf;
    const halfW = halfH * probe.aspect;
    right.setFromMatrixColumn(probe.matrixWorld, 0);
    up.setFromMatrixColumn(probe.matrixWorld, 1);
    target.addScaledVector(right, ((minX + maxX) / 2 - free.cx) * halfW);
    target.addScaledVector(up, ((minY + maxY) / 2 - free.cy) * halfH);
    dist *= Math.max((maxX - minX) / 2 / (free.fx * fill), (maxY - minY) / 2 / (free.fy * fill));
  }
  return { target, position: target.clone().addScaledVector(dir, dist), dist };
}
