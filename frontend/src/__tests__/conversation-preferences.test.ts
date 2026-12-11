import { afterEach, describe, expect, it } from 'vitest';
import { readIdleTimeout, saveIdleTimeout } from '../app/conversation-preferences';

const key = 'jarvis-voice-idle-seconds';
afterEach(() => localStorage.removeItem(key));

describe('voice inactivity preference', () => {
  it('defaults to one minute without adjusting the session grant', () => {
    expect(readIdleTimeout()).toBe(60);
  });

  it('persists an allowed timeout', () => {
    saveIdleTimeout(120);
    expect(readIdleTimeout()).toBe(120);
  });

  it.each(['0', '900', '30abc'])('uses the default for invalid storage: %s', value => {
    localStorage.setItem(key, value);
    expect(readIdleTimeout()).toBe(60);
  });
});
