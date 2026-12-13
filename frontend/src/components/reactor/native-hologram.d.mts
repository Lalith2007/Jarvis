import type { ReactorState } from './reactor-state';

export type HologramStatus = 'ready' | 'context-lost' | 'pressure' | 'failed' | 'disposed';

export function mountHologram(
  canvas: HTMLCanvasElement,
  stage: HTMLElement,
  onStatus: (status: HologramStatus) => void,
): {
  setState(state: ReactorState): void;
  setAudioAmplitude(level: number): void;
  setReducedMotion(reduced: boolean): void;
  dispose(): void;
};
