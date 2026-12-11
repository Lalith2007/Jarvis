const KEY = 'jarvis-voice-idle-seconds';
export const IDLE_TIMEOUTS = [30, 60, 120] as const;

export function readIdleTimeout(): number {
  try {
    const value = localStorage.getItem(KEY);
    return IDLE_TIMEOUTS.find(seconds => String(seconds) === value) ?? 60;
  } catch {
    return 60;
  }
}

export function saveIdleTimeout(seconds: number): void {
  if (!IDLE_TIMEOUTS.some(allowed => allowed === seconds)) throw new RangeError('Unsupported voice timeout');
  localStorage.setItem(KEY, String(seconds));
}
