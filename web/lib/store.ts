"use client";

/**
 * The view's state (round, selection, panels, camera framing, loaded rounds). One store per run view,
 * created with the round asked for in the address, so the server's HTML and the
 * hydrated page agree from the first render (a module-wide store would render its
 * default round on the server).
 */

import { createContext, useContext } from "react";
import { createStore, type StoreApi, useStore } from "zustand";

import type { RoundFile } from "./types";

/** The framed views the camera can switch between. */
export type CameraView = "hall" | "plot";

/** A request to the camera rig: frame a view, zoom into a zone, or go back from it.
 * `n` counts the requests, so asking for the same view again frames it again. */
export interface CameraRequest {
  kind: CameraView | "zone" | "back";
  n: number;
}

export interface ViewState {
  round: number;
  selectedId: string | null;
  hoveredId: string | null;
  logOpen: boolean;
  panelOpen: boolean;
  playing: boolean;
  rounds: Record<number, RoundFile>;
  /** The framed view: the hall (the buildings), or the whole plot. */
  view: CameraView;
  /** The zone zoomed into (double-click), or null. */
  zoneId: string | null;
  cameraRequest: CameraRequest;
  setRound: (round: number) => void;
  select: (id: string | null) => void;
  hover: (id: string | null) => void;
  setLogOpen: (open: boolean) => void;
  setPanelOpen: (open: boolean) => void;
  setPlaying: (playing: boolean) => void;
  putRound: (data: RoundFile) => void;
  setView: (view: CameraView) => void;
  zoomToZone: (zoneId: string) => void;
  /** Leave the zone zoom (back to the view before it). False when not zoomed in. */
  zoomBack: () => boolean;
}

export type ViewStore = StoreApi<ViewState>;

export function createViewStore(init: {
  round: number;
  selectedId: string | null;
  view?: CameraView;
}): ViewStore {
  const view = init.view ?? "hall";
  return createStore<ViewState>((set, get) => ({
    round: init.round,
    selectedId: init.selectedId,
    hoveredId: null,
    logOpen: false,
    panelOpen: true,
    playing: false,
    rounds: {},
    view,
    zoneId: null,
    cameraRequest: { kind: view, n: 0 },
    setRound: (round) => set({ round }),
    select: (selectedId) => set({ selectedId, panelOpen: true }),
    hover: (hoveredId) => set({ hoveredId }),
    setLogOpen: (logOpen) => set({ logOpen }),
    setPanelOpen: (panelOpen) => set({ panelOpen }),
    setPlaying: (playing) => set({ playing }),
    putRound: (data) => set((s) => ({ rounds: { ...s.rounds, [data.round]: data } })),
    setView: (view) =>
      set((s) => ({ view, zoneId: null, cameraRequest: { kind: view, n: s.cameraRequest.n + 1 } })),
    zoomToZone: (zoneId) =>
      set((s) => ({ zoneId, cameraRequest: { kind: "zone", n: s.cameraRequest.n + 1 } })),
    zoomBack: () => {
      if (get().zoneId === null) return false;
      set((s) => ({ zoneId: null, cameraRequest: { kind: "back", n: s.cameraRequest.n + 1 } }));
      return true;
    },
  }));
}

export const ViewContext = createContext<ViewStore | null>(null);

export function useViewStore(): ViewStore {
  const store = useContext(ViewContext);
  if (!store) throw new Error("useView outside a run view");
  return store;
}

export function useView<T>(selector: (s: ViewState) => T): T {
  return useStore(useViewStore(), selector);
}
