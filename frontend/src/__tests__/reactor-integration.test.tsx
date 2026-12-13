import { act, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ReactorCore } from '../components/reactor/ReactorCore';

const fixture = vi.hoisted(() => ({
  nativeVoice: { desktopState: 'Online', phase: 'idle' }, supported: true,
  status: 'awake', armed: true, awake: false, audioLevel: 0.53, playbackLevel: 0.81,
}));
const driver = vi.hoisted(() => ({
  mount: vi.fn(), dispose: vi.fn(), setState: vi.fn(), setAudioAmplitude: vi.fn(), setReducedMotion: vi.fn(),
}));
vi.mock('../components/reactor/native-hologram.mjs', () => ({ mountHologram: driver.mount }));
vi.mock('../app/voice-runtime', () => ({ useVoiceRuntime: () => fixture }));
vi.mock('../hooks/usePlatformEvents', () => ({ usePlatformEvents: () => ({ events: [] }) }));
vi.mock('../components/reactor/JarvisRuntimePanel', () => ({ JarvisRuntimePanel: ({ state }: { state: string }) => <span>{state}</span> }));

beforeEach(() => {
  vi.clearAllMocks();
  fixture.nativeVoice.desktopState = 'Online';
  fixture.status = 'awake';
  fixture.armed = true;
  fixture.supported = true;
  driver.mount.mockReturnValue(driver);
  localStorage.clear();
});

describe('native dashboard reactor', () => {
  it('passes only the current authoritative state and the matching consented meter', async () => {
    const view = render(<ReactorCore />);
    await waitFor(() => expect(driver.setState).toHaveBeenLastCalledWith('online'));
    expect(driver.setAudioAmplitude).toHaveBeenLastCalledWith(0);
    fixture.status = 'listening';
    view.rerender(<ReactorCore />);
    expect(driver.setState).toHaveBeenLastCalledWith('listening');
    expect(driver.setAudioAmplitude).toHaveBeenLastCalledWith(0.53);
    fixture.armed = false;
    view.rerender(<ReactorCore />);
    expect(driver.setState).toHaveBeenLastCalledWith('online');
    expect(driver.setAudioAmplitude).toHaveBeenLastCalledWith(0);
    fixture.status = 'speaking';
    view.rerender(<ReactorCore />);
    expect(driver.setState).toHaveBeenLastCalledWith('speaking');
    expect(driver.setAudioAmplitude).toHaveBeenLastCalledWith(0.81);
    fixture.nativeVoice.desktopState = 'Shutting down';
    view.rerender(<ReactorCore />);
    expect(driver.setState).toHaveBeenLastCalledWith('shutting_down');
    expect(driver.setAudioAmplitude).toHaveBeenLastCalledWith(0);
    expect(screen.queryByRole('button', { name: 'Start demo' })).not.toBeInTheDocument();
    view.unmount();
    expect(driver.dispose).toHaveBeenCalledOnce();
  });

  it('keeps the old instrument until the first rendered frame and on context loss or pressure', async () => {
    const view = render(<ReactorCore />);
    await waitFor(() => expect(driver.mount).toHaveBeenCalledOnce());
    const status = driver.mount.mock.lastCall![2] as (status: string) => void;
    const fallback = () => view.container.querySelector('.reactor-instrument');
    expect(fallback()).toBeInTheDocument();
    act(() => status('ready'));
    expect(fallback()).not.toBeInTheDocument();
    act(() => status('context-lost'));
    expect(fallback()).toBeInTheDocument();
    act(() => status('ready'));
    expect(fallback()).not.toBeInTheDocument();
    act(() => status('pressure'));
    expect(fallback()).toBeInTheDocument();
  });

  it('leaves the fallback on a mount failure and honors the saved reduced-motion setting', async () => {
    localStorage.setItem('jarvis-settings', JSON.stringify({ reducedMotion: true }));
    const reduced = render(<ReactorCore />);
    await waitFor(() => expect(driver.setReducedMotion).toHaveBeenCalledWith(true));
    reduced.unmount();
    driver.mount.mockImplementationOnce(() => { throw new Error('WebGL unavailable'); });
    const failed = render(<ReactorCore />);
    await waitFor(() => expect(failed.container.querySelector('[data-graphics="failed"]')).toBeInTheDocument());
    expect(failed.container.querySelector('.reactor-instrument')).toBeInTheDocument();
  });

  it('keeps the compact Intelligence reactor unchanged', () => {
    const view = render(<ReactorCore compact />);
    expect(view.container.querySelector('.reactor-instrument')).toBeInTheDocument();
    expect(view.container.querySelector('canvas')).not.toBeInTheDocument();
    expect(driver.mount).not.toHaveBeenCalled();
  });
});
