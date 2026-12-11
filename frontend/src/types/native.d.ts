import type { PlatformEvent } from "../services/platformEvents";

export type NativeVoiceState = {
  phase: 'disabled' | 'initializing' | 'awaiting-consent' | 'awaiting-permission' | 'ready' | 'listening' | 'failed';
  message: string;
  desktopState: 'Initializing systems' | 'Online' | 'Unavailable' | 'Shutting down';
  backendReady: boolean;
  available: boolean;
  enabled: boolean;
  fixture: boolean;
};

export type OwnedService = {
  name: 'Backend' | 'Studio supervisor' | 'Wake listener';
  state: 'Not running' | 'Running' | 'Ready' | 'Stopping';
  pid?: number;
};

declare global {
  interface Window {
    jarvisNative?: {
      isNative: true;
      platform: NodeJS.Platform;
      backendOrigin?: string;
      openSession: () => Promise<string>;
      voiceSession: () => Promise<string>;
      voiceState?: () => Promise<NativeVoiceState>;
      enableVoice?: () => Promise<NativeVoiceState>;
      disableVoice?: () => Promise<NativeVoiceState>;
      endVoiceSession?: () => Promise<void>;
      pollMissionEvents: (sessionId: string) => Promise<PlatformEvent[]>;
      stopMissionEvents: (sessionId: string) => Promise<void>;
      showDashboard: () => Promise<boolean>;
      hideDashboard: () => Promise<boolean>;
      getWakeDiagnostics: () => Promise<any>;
      ownedServices?: () => Promise<OwnedService[]>;
      consumePendingWake: () => Promise<string | null>;
      setWakeState: (awake: boolean) => void;
      logRuntime: (payload: Record<string, unknown>) => void;
      onNativeCommand: (callback: (payload: { type: string; state?: NativeVoiceState }) => void) => () => void;
    };
  }
}
