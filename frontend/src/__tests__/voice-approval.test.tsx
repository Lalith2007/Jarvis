import { act, cleanup, render, renderHook, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { useJarvisVoiceRuntime } from '../hooks/use-jarvis-voice-runtime';
import { VoiceRuntimeContext } from '../app/voice-runtime';
import { saveIdleTimeout } from '../app/conversation-preferences';
import { ReactorCore } from '../components/reactor/ReactorCore';
import type { NativeVoiceState } from '../types/native';

const post = vi.hoisted(() => vi.fn().mockResolvedValue({ status: 200 }));
vi.mock('axios', () => ({ default: { create: () => ({ post }), isAxiosError: () => false } }));

function nativeVoice(voiceSession: () => Promise<string>) {
  let listener: Parameters<NonNullable<Window['jarvisNative']>['onNativeCommand']>[0] | undefined;
  vi.stubGlobal('jarvisNative', {
    voiceSession,
    logRuntime: vi.fn(),
    consumePendingWake: async () => null,
    setWakeState: vi.fn(),
    onNativeCommand: (callback: typeof listener) => {
      listener = callback;
      return () => { listener = undefined; };
    },
  });
  return (type = 'voice-input-revoked', state?: NativeVoiceState) => listener?.({ type, state });
}

afterEach(() => {
  cleanup();
  post.mockClear();
  localStorage.removeItem('jarvis-voice-idle-seconds');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('native voice consent', () => {
  it('keeps microphone off available during a conversation without an end button', () => {
    const configureVoice = vi.fn();
    const hook = renderHook(useJarvisVoiceRuntime);
    render(<MemoryRouter><VoiceRuntimeContext.Provider value={{
      ...hook.result.current, awake: true, armed: true, supported: true, configureVoice,
    }}><ReactorCore /></VoiceRuntimeContext.Provider></MemoryRouter>);
    screen.getByRole('button', { name: 'Turn microphone off' }).click();
    expect(configureVoice).toHaveBeenCalledWith(false);
    expect(screen.queryByRole('button', { name: /end voice conversation/i })).toBeNull();
  });

  it('does not claim wake is active before native readiness and consent', async () => {
    nativeVoice(async () => { throw new Error('Not approved'); });
    window.jarvisNative!.voiceState = async () => ({ phase: 'disabled',
      message: 'Reviewed Jarvis2 provisioning is missing.', desktopState: 'Unavailable',
      backendReady: true, available: false, enabled: false, fixture: true });
    function Panel() {
      return <VoiceRuntimeContext.Provider value={useJarvisVoiceRuntime()}>
        <ReactorCore />
      </VoiceRuntimeContext.Provider>;
    }
    render(<MemoryRouter><Panel /></MemoryRouter>);
    expect((await screen.findByText('Unavailable', { exact: true })).closest('[data-reactor-state]')?.getAttribute('data-reactor-state')).toBe('unavailable');
    expect(screen.getByText('Microphone off')).toBeTruthy();
    expect(screen.getByText('Test mode')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Diagnostics' }).getAttribute('href')).toBe('/settings/diagnostics');
    expect(screen.queryByText(/Jarvis2|provisioning|Runtime/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Set Up Voice' })).toBeNull();
  });

  it('announces startup, verified readiness, and live wake activity separately', async () => {
    const emit = nativeVoice(async () => 'owner-fixture');
    const disableVoice = vi.fn().mockResolvedValue({ phase: 'disabled', message: 'Microphone off',
      desktopState: 'Online', backendReady: true, available: true, enabled: false, fixture: false });
    window.jarvisNative!.disableVoice = disableVoice;
    const ready: NativeVoiceState = { phase: 'awaiting-consent', message: 'Protected voice ready', desktopState: 'Online',
      backendReady: true, available: true, enabled: false, fixture: false };
    window.jarvisNative!.voiceState = async () => ready;
    function Panel() {
      return <VoiceRuntimeContext.Provider value={useJarvisVoiceRuntime()}>
        <ReactorCore />
      </VoiceRuntimeContext.Provider>;
    }
    render(<MemoryRouter><Panel /></MemoryRouter>);
    expect(screen.getByText('Initializing systems')).toBeTruthy();
    expect(await screen.findByText('Online')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Set up voice' })).toBeTruthy();
    act(() => emit('voice-status', { ...ready, phase: 'ready', enabled: true }));
    expect(screen.getByText('Waiting for microphone')).toBeTruthy();
    expect(screen.queryByText('Listening')).toBeNull();
    act(() => emit('voice-status', { ...ready, phase: 'listening', enabled: true }));
    expect(screen.getByText('Listening')).toBeTruthy();
    expect(screen.getByText('Microphone on')).toBeTruthy();
    await act(async () => screen.getByRole('button', { name: 'Turn microphone off' }).click());
    expect(disableVoice).toHaveBeenCalledOnce();
    expect(screen.getByText('Microphone off')).toBeTruthy();
    act(() => emit('voice-status', { ...ready, desktopState: 'Shutting down' }));
    expect(screen.getByText('Shutting down')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Set up voice' })).toBeNull();
  });

  it('does not open the microphone before desktop approval', async () => {
    const getUserMedia = vi.fn();
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
    nativeVoice(async () => { throw new Error('Not approved'); });
    const { result } = renderHook(useJarvisVoiceRuntime);
    await act(() => result.current.arm());
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(result.current.error).toContain('desktop tray');
  });

  it('starts conversation capture on a native wake, not when the dashboard mounts', async () => {
    const getUserMedia = vi.fn().mockRejectedValue(new Error('Permission denied by macOS'));
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
    const emit = nativeVoice(async () => 'owner-fixture');
    const { result } = renderHook(useJarvisVoiceRuntime);
    expect(getUserMedia).not.toHaveBeenCalled();
    await act(async () => emit('native-wake-word'));
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(result.current.error).toBe('Permission denied by macOS');
    expect(result.current.armed).toBe(false);
  });

  it.each(['played', 'interrupted', 'escape'] as const)('settles scoped playback as %s, never both', async outcome => {
    const session_id = crypto.randomUUID();
    const mission_id = crypto.randomUUID();
    const delivery_id = crypto.randomUUID();
    const stopMic = vi.fn();
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: stopMic }] }) } });
    const emit = nativeVoice(async () => session_id);
    window.jarvisNative!.showDashboard = async () => true;
    const player = { connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(), onended: null as (() => void) | null };
    const record = vi.fn();
    const endSession = vi.fn().mockResolvedValue(undefined);
    window.jarvisNative!.endVoiceSession = endSession;
    let microphoneSample = 192;
    const interval = vi.spyOn(window, 'setInterval');
    const clock = vi.spyOn(performance, 'now');
    let decoded!: (buffer: AudioBuffer) => void;
    vi.stubGlobal('AudioContext', class {
      state = 'running';
      destination = {};
      resume = async () => {};
      close = async () => {};
      createAnalyser = () => ({ getByteTimeDomainData: (samples: Uint8Array) => samples.fill(microphoneSample) });
      createMediaStreamSource = () => ({ connect: vi.fn() });
      createBufferSource = () => player;
      decodeAudioData = () => new Promise(resolve => { decoded = resolve; });
    });
    vi.stubGlobal('MediaRecorder', class { state = 'inactive'; start = record; });
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => new Response([
      { type: 'chunk', content: 'Synthetic greeting' },
      { type: 'voice', content: { wav_base64: 'dGVzdA==' }, mission_id, delivery_id },
      { type: 'done' },
    ].map(event => `data: ${JSON.stringify({ session_id, ...event })}\n\n`).join(''),
    { headers: { 'Content-Type': 'text/event-stream' } })));
    const { result } = renderHook(useJarvisVoiceRuntime);
    await act(async () => emit('native-wake-word'));
    expect(player.start).not.toHaveBeenCalled();
    if (outcome === 'interrupted') act(() => emit());
    await act(async () => decoded({} as AudioBuffer));
    if (outcome === 'played') {
      expect(player.start).toHaveBeenCalledOnce();
      expect(result.current.status).toBe('speaking');
      const [frame, meter] = interval.mock.calls.filter(([, delay]) => delay === 50).map(([callback]) => callback as () => void);
      act(meter);
      expect(result.current.playbackLevel).toBeGreaterThan(0);
      expect(frame).toBeTypeOf('function');
      act(() => { frame(); emit('native-wake-word'); });
      expect(record).not.toHaveBeenCalled();
      clock.mockReturnValue(1_000);
      act(() => player.onended?.());
      expect(result.current.playbackLevel).toBe(0);
      clock.mockReturnValue(1_100);
      act(frame);
      expect(record).not.toHaveBeenCalled();
      clock.mockReturnValue(1_500);
      act(frame);
      expect(record).toHaveBeenCalledOnce();
      saveIdleTimeout(30);
      microphoneSample = 128;
      clock.mockReturnValue(2_000);
      act(frame);
      clock.mockReturnValue(31_999);
      act(frame);
      expect(endSession).not.toHaveBeenCalled();
      clock.mockReturnValue(32_000);
      act(frame);
      expect(endSession).toHaveBeenCalledOnce();
      act(() => emit());
    } else if (outcome === 'escape') {
      const staleEnd = player.onended;
      act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); });
      expect(player.stop).toHaveBeenCalledOnce();
      expect(result.current.status).toBe('listening');
      act(() => { staleEnd?.(); emit(); });
    } else {
      expect(player.start).not.toHaveBeenCalled();
    }
    expect(stopMic).toHaveBeenCalledOnce();
    const observations = vi.mocked(window.jarvisNative!.logRuntime).mock.calls.map(([row]) => row)
      .filter(row => row.stage === 'Audio playback' && row.status !== 'started');
    const expected = outcome === 'escape' ? 'interrupted' : outcome;
    expect(observations).toEqual([expect.objectContaining({ status: expected, session_id, mission_id, delivery_id })]);
    expect(post.mock.calls.filter(([url]) => url.endsWith('/ack')).map(([, body]) => body)).toEqual([{ outcome: expected }]);
  });

  it('releases a microphone returned after consent was revoked', async () => {
    const stop = vi.fn();
    let supplyMedia!: (stream: { getTracks: () => { stop: () => void }[] }) => void;
    const getUserMedia = vi.fn(() => new Promise(resolve => { supplyMedia = resolve; }));
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
    const revoke = nativeVoice(async () => 'owner-fixture');
    const { result } = renderHook(useJarvisVoiceRuntime);
    let arming!: Promise<void>;
    await act(async () => { arming = result.current.arm(); });
    expect(getUserMedia).toHaveBeenCalledOnce();
    act(() => revoke());
    await act(async () => {
      supplyMedia({ getTracks: () => [{ stop }] });
      await arming;
    });
    expect(stop).toHaveBeenCalledOnce();
    expect(result.current.armed).toBe(false);
    expect(result.current.status).toBe('offline');
  });
});
