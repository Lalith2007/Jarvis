export const SETTINGS_KEY = 'jarvis-settings';

export function readReactorMotionPreference(): boolean {
  try {
    return JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? '{}')?.reducedMotion === true;
  } catch {
    return false;
  }
}
