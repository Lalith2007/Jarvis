import { create } from "zustand";
import type { ChatMessage, ReactorMode } from "../types/jarvis";

interface JarvisState {
  reactorMode: ReactorMode;
  reactorInterrupted: boolean;
  activeSector: string | null;
  runtimeAwake: boolean;
  sidebarOpen: boolean;
  commandPaletteOpen: boolean;
  messages: ChatMessage[];
  voiceErrorDetails: { stage: string; reason?: string; latency?: number; exception?: string } | null;
  setReactorMode: (mode: ReactorMode, sector?: string | null) => void;
  interruptReactor: () => void;
  setRuntimeAwake: (awake: boolean) => void;
  setSidebarOpen: (open: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  addMessage: (message: ChatMessage) => void;
  updateMessage: (id: string, patch: Partial<ChatMessage>) => void;
  setVoiceErrorDetails: (details: { stage: string; reason?: string; latency?: number; exception?: string } | null) => void;
}

let interruptionTimer: ReturnType<typeof setTimeout> | undefined;

export const useJarvisStore = create<JarvisState>((set) => ({
  reactorMode: "offline",
  reactorInterrupted: false,
  activeSector: null,
  runtimeAwake: false,
  sidebarOpen: false,
  commandPaletteOpen: false,
  messages: [],
  voiceErrorDetails: null,
  setReactorMode: (reactorMode, activeSector = null) => set({ reactorMode, activeSector }),
  interruptReactor: () => {
    clearTimeout(interruptionTimer);
    set({ reactorInterrupted: true });
    interruptionTimer = setTimeout(() => set({ reactorInterrupted: false }), 760);
  },
  setRuntimeAwake: (runtimeAwake) => set({ runtimeAwake }),
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),
  addMessage: (message) => set((state) => ({ messages: [...state.messages, message] })),
  updateMessage: (id, patch) => set((state) => ({ messages: state.messages.map((message) => message.id === id ? { ...message, ...patch } : message) })),
  setVoiceErrorDetails: (voiceErrorDetails) => set({ voiceErrorDetails }),
}));
