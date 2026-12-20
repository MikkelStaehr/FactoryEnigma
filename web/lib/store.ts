"use client";

/**
 * The view's state (round, selection, panels, loaded rounds). One store per run view,
 * created with the round asked for in the address, so the server's HTML and the
 * hydrated page agree from the first render (a module-wide store would render its
 * default round on the server).
 */

import { createContext, useContext } from "react";
import { createStore, type StoreApi, useStore } from "zustand";

import type { RoundFile } from "./types";

export interface ViewState {
  round: number;
  selectedId: string | null;
  hoveredId: string | null;
  logOpen: boolean;
  panelOpen: boolean;
  playing: boolean;
  rounds: Record<number, RoundFile>;
  setRound: (round: number) => void;
  select: (id: string | null) => void;
  hover: (id: string | null) => void;
  setLogOpen: (open: boolean) => void;
  setPanelOpen: (open: boolean) => void;
  setPlaying: (playing: boolean) => void;
  putRound: (data: RoundFile) => void;
}

export type ViewStore = StoreApi<ViewState>;

export function createViewStore(init: { round: number; selectedId: string | null }): ViewStore {
  return createStore<ViewState>((set) => ({
    round: init.round,
    selectedId: init.selectedId,
    hoveredId: null,
    logOpen: false,
    panelOpen: true,
    playing: false,
    rounds: {},
    setRound: (round) => set({ round }),
    select: (selectedId) => set({ selectedId, panelOpen: true }),
    hover: (hoveredId) => set({ hoveredId }),
    setLogOpen: (logOpen) => set({ logOpen }),
    setPanelOpen: (panelOpen) => set({ panelOpen }),
    setPlaying: (playing) => set({ playing }),
    putRound: (data) => set((s) => ({ rounds: { ...s.rounds, [data.round]: data } })),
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
