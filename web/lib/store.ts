"use client";

import { create } from "zustand";

import type { RoundFile } from "./types";

interface ViewState {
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

export const useView = create<ViewState>((set) => ({
  round: 1,
  selectedId: null,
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
