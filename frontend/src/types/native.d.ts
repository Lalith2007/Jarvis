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

export type NativeHostedState = {
  test: boolean;
  available: boolean;
  localCheck: boolean;
  storageCheck?: boolean;
  canOpen: boolean;
  active: boolean;
  pending: boolean;
  remaining: number;
  expiresAt: number | null;
  message: string;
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
      hostedStatus?: () => Promise<NativeHostedState>;
      openHosted?: (bounds?: Pick<DOMRect, 'x' | 'y' | 'width' | 'height'>) => Promise<NativeHostedState>;
      revokeHosted?: () => Promise<NativeHostedState>;
      consumePendingWake: () => Promise<string | null>;
      setWakeState: (awake: boolean) => void;
      logRuntime: (payload: Record<string, unknown>) => void;
      onNativeCommand: (callback: (payload: { type: string; state?: NativeVoiceState }) => void) => () => void;
    };
  }
}
