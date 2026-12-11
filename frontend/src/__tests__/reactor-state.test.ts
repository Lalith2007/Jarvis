import { describe, expect, it } from 'vitest';
import { missionActivity, resolveReactorState } from '../components/reactor/reactor-state';
import type { PlatformEvent } from '../services/platformEvents';

const ready = { desktop: 'Online', voice: 'offline', armed: false, awake: false, wakeListening: false,
  activity: 'idle', mission: undefined, interrupted: false } as const;

describe('reactor state', () => {
  it.each([
    [{ desktop: 'Initializing systems' }, 'initializing'],
    [{ desktop: undefined }, 'standby'],
    [{}, 'online'],
    [{ awake: true, wakeListening: true }, 'standby'],
    [{ wakeListening: true }, 'listening'],
    [{ awake: true, armed: true, voice: 'listening' }, 'listening'],
    [{ armed: false, voice: 'listening' }, 'online'],
    [{ voice: 'processing', wakeListening: true }, 'thinking'],
    [{ activity: 'thinking', wakeListening: true }, 'thinking'],
    [{ mission: 'planning', activity: 'thinking' }, 'planning'],
    [{ mission: 'executing', desktop: 'Unavailable', activity: 'thinking' }, 'executing'],
    [{ mission: 'executing' }, 'online'],
    [{ voice: 'speaking', mission: 'executing' }, 'speaking'],
    [{ activity: 'speaking' }, 'online'],
    [{ interrupted: true, wakeListening: true }, 'interrupted'],
    [{ desktop: 'Unavailable', wakeListening: true }, 'unavailable'],
    [{ desktop: 'Shutting down', voice: 'speaking' }, 'shutting_down'],
  ] as const)('resolves %j as %s', (input, expected) => {
    expect(resolveReactorState({ ...ready, ...input })).toBe(expected);
  });

  it('uses real scoped mission phases and clears them on pause or settlement', () => {
    const event = (event_type: string, mission_id = 'one'): PlatformEvent => ({
      event_type, mission_id, id: `${mission_id}-${event_type}`, timestamp: '', session_id: 'fixture', subsystem: 'mission',
    });
    expect(missionActivity([event('MissionStarted')])).toBeUndefined();
    expect(missionActivity([event('planning'), event('node_queued')])).toBe('planning');
    expect(missionActivity([event('planning'), event('executing')])).toBe('executing');
    expect(missionActivity([event('planning'), event('executing', 'two'), event('MissionFailed', 'two')])).toBe('planning');
    expect(missionActivity([event('executing'), event('MissionPaused')])).toBeUndefined();
    expect(missionActivity([event('executing'), event('MissionPaused'), event('MissionResumed')])).toBe('executing');
    for (const terminal of ['MissionCompleted', 'MissionFailed', 'MissionCancelled', 'MissionCancelling']) {
      expect(missionActivity([event('executing'), event(terminal), event('node_started')])).toBeUndefined();
    }
  });
});
