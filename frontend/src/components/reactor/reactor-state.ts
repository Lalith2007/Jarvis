import type { PlatformEvent } from '../../services/platformEvents';
import type { NativeVoiceState } from '../../types/native';
import type { ReactorMode } from '../../types/jarvis';
import type { useVoiceRuntime } from '../../app/voice-runtime';

export const REACTOR_LABELS = {
  initializing: 'Initializing systems',
  standby: 'Standby',
  online: 'Online',
  listening: 'Listening',
  thinking: 'Thinking',
  planning: 'Planning',
  executing: 'Executing',
  speaking: 'Speaking',
  interrupted: 'Interrupted',
  unavailable: 'Unavailable',
  shutting_down: 'Shutting down',
} as const;

export type ReactorState = keyof typeof REACTOR_LABELS;
type MissionActivity = 'planning' | 'executing';

export function missionActivity(events: readonly PlatformEvent[]): MissionActivity | undefined {
  const settled = new Set<string>();
  for (let index = events.length - 1; index >= 0; index--) {
    const { mission_id, event_type } = events[index];
    if (settled.has(mission_id)) continue;
    switch (event_type) {
      case 'MissionCompleted': case 'MissionFailed': case 'MissionCancelled':
      case 'MissionPaused': case 'MissionCancelling':
        settled.add(mission_id);
        break;
      case 'planning': return 'planning';
      case 'executing': case 'MissionResumed': return 'executing';
    }
  }
}

export function resolveReactorState({ desktop, voice, armed, awake, wakeListening, activity, mission, interrupted }: {
  desktop: NativeVoiceState['desktopState'] | undefined;
  voice: ReturnType<typeof useVoiceRuntime>['status'];
  armed: boolean;
  awake: boolean;
  wakeListening: boolean;
  activity: ReactorMode;
  mission: MissionActivity | undefined;
  interrupted: boolean;
}): ReactorState {
  if (desktop === 'Shutting down') return 'shutting_down';
  if (desktop === 'Initializing systems') return 'initializing';
  if (voice === 'speaking') return 'speaking';
  if (interrupted) return 'interrupted';
  if (activity === 'planning') return 'planning';
  if (['executing', 'browsing', 'coding', 'collaborating'].includes(activity)) return 'executing';
  if (voice === 'processing' || ['thinking', 'routing', 'memory'].includes(activity)) return mission ?? 'thinking';
  if (armed && voice === 'listening') return 'listening';
  if (desktop === 'Unavailable' || activity === 'error' || voice === 'error') return 'unavailable';
  if (awake) return 'standby';
  if (desktop === 'Online' && wakeListening) return 'listening';
  return desktop === 'Online' ? 'online' : 'standby';
}
