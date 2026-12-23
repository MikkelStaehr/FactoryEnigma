import { PerspectiveCamera, Vector3 } from "three";
import { describe, expect, it } from "vitest";

import {
  FILL,
  fitView,
  framePoints,
  freeArea,
  freeNdc,
  VIEW_DIRECTION,
} from "@/lib/camera";
import { computeLayout } from "@/lib/layout";
import { createViewStore } from "@/lib/store";

import { manifest } from "./fixtures";

const layout = computeLayout(manifest);
const W = 1600;
const H = 900;

/** A camera set up as the rig sets it: the view offset centres the free screen. */
function rigCamera(): PerspectiveCamera {
  const camera = new PerspectiveCamera(22, W / H, 5, 3000);
  const free = freeArea(W, H, true);
  camera.setViewOffset(W, H, W / 2 - (free.left + free.right) / 2, H / 2 - (free.top + free.bottom) / 2, W, H);
  camera.updateProjectionMatrix();
  return camera;
}

/** The points' extent on screen, as shares of the free screen, and their centre (NDC). */
function onScreen(camera: PerspectiveCamera, points: Vector3[]) {
  camera.updateMatrixWorld();
  const free = freeNdc(W, H);
  const xs: number[] = [];
  const ys: number[] = [];
  for (const q of points) {
    const p = q.clone().project(camera);
    xs.push(p.x);
    ys.push(p.y);
  }
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  return {
    fillX: (maxX - minX) / 2 / free.fx,
    fillY: (maxY - minY) / 2 / free.fy,
    dx: (minX + maxX) / 2 - free.cx,
    dy: (minY + maxY) / 2 - free.cy,
  };
}

function framed(kind: "hall" | "plot", fill: number) {
  const camera = rigCamera();
  const points = framePoints(layout, { kind })!;
  const pose = fitView(camera, points, VIEW_DIRECTION, fill, freeNdc(W, H));
  camera.position.copy(pose.position);
  camera.lookAt(pose.target);
  return onScreen(camera, points);
}

describe("fitView", () => {
  it("frames the hall at about 70 % of the free screen, centred in it", () => {
    const s = framed("hall", FILL.hall);
    expect(Math.max(s.fillX, s.fillY)).toBeCloseTo(0.7, 2);
    expect(Math.abs(s.dx)).toBeLessThan(0.005);
    expect(Math.abs(s.dy)).toBeLessThan(0.005);
  });

  it("frames the whole plot with a little air, and the hall closer than the plot", () => {
    const plot = framed("plot", FILL.plot);
    expect(Math.max(plot.fillX, plot.fillY)).toBeCloseTo(0.95, 2);
    const camera = rigCamera();
    const free = freeNdc(W, H);
    const hall = fitView(camera, framePoints(layout, { kind: "hall" })!, VIEW_DIRECTION, FILL.hall, free);
    const whole = fitView(camera, framePoints(layout, { kind: "plot" })!, VIEW_DIRECTION, FILL.plot, free);
    expect(hall.dist).toBeLessThan(whole.dist);
  });

  it("does not move the camera it measures with", () => {
    const camera = rigCamera();
    camera.position.set(1, 2, 3);
    fitView(camera, framePoints(layout, { kind: "hall" })!, VIEW_DIRECTION, FILL.hall, freeNdc(W, H));
    expect(camera.position.toArray()).toEqual([1, 2, 3]);
  });
});

describe("framePoints", () => {
  it("frames the hall with everything that stands in any round, so every round looks the same", () => {
    const points = framePoints(layout, { kind: "hall" })!;
    const power = layout.items.get("U-PWR-1")!; // in the yard behind the building
    expect(Math.min(...points.map((p) => p.z))).toBeLessThanOrEqual(power.z - power.d / 2);
    for (const b of layout.items.values()) {
      expect(Math.max(...points.map((p) => p.y))).toBeGreaterThanOrEqual(b.y + b.h);
    }
  });

  it("frames a zone up to its tallest element, and nothing for an unknown zone", () => {
    const zone = layout.zones[0]!;
    const points = framePoints(layout, { kind: "zone", zoneId: zone.element.id })!;
    const tallest = Math.max(
      ...[...layout.items.values()].filter((b) => b.zoneId === zone.element.id).map((b) => b.h),
    );
    expect(Math.max(...points.map((p) => p.y))).toBe(Math.max(2, tallest));
    expect(Math.min(...points.map((p) => p.x))).toBeCloseTo(zone.rect.x - zone.rect.w / 2);
    expect(framePoints(layout, { kind: "zone", zoneId: "Z-NONE" })).toBeNull();
  });
});

describe("camera requests in the view store", () => {
  it("starts in the view asked for, zooms into a zone and goes back", () => {
    const store = createViewStore({ round: 1, selectedId: null, view: "plot" });
    expect(store.getState().cameraRequest).toEqual({ kind: "plot", n: 0 });
    expect(store.getState().zoomBack()).toBe(false); // not zoomed in: Escape clears the selection

    store.getState().zoomToZone("Z-PROD");
    expect(store.getState().zoneId).toBe("Z-PROD");
    expect(store.getState().cameraRequest).toEqual({ kind: "zone", n: 1 });

    expect(store.getState().zoomBack()).toBe(true);
    expect(store.getState().zoneId).toBeNull();
    expect(store.getState().cameraRequest).toEqual({ kind: "back", n: 2 });
    expect(store.getState().view).toBe("plot");
  });

  it("switching the view leaves a zone zoom, and asking again frames again", () => {
    const store = createViewStore({ round: 1, selectedId: null });
    expect(store.getState().view).toBe("hall");
    store.getState().zoomToZone("Z-WH");
    store.getState().setView("hall");
    expect(store.getState().zoneId).toBeNull();
    expect(store.getState().cameraRequest).toEqual({ kind: "hall", n: 2 });
    store.getState().setView("hall");
    expect(store.getState().cameraRequest.n).toBe(3);
  });
});
