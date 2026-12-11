import { Mic, MicOff } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useVoiceRuntime } from '../../app/voice-runtime';
import { REACTOR_LABELS, type ReactorState } from './reactor-state';

export function JarvisRuntimePanel({ state }: { state: ReactorState }) {
  const { nativeVoice, configureVoice, changingVoice, armed, status, supported, error } = useVoiceRuntime();
  const phase = nativeVoice?.phase;
  const microphoneOn = armed || phase === 'listening';
  const voiceUnavailable = phase === 'failed' || Boolean(error);
  const shuttingDown = state === 'shutting_down';
  const canSetUp = !shuttingDown && nativeVoice?.available &&
    (phase === 'disabled' || phase === 'awaiting-consent' || phase === 'awaiting-permission' || phase === 'failed');

  return (
    <div className="reactor-status">
      <div className="reactor-indicators" role="status">
        <b>{REACTOR_LABELS[state]}</b>
        {nativeVoice?.fixture && <span className="test-mode" title="Simulated responses for testing">Test mode</span>}
        {supported && (
          <span className={`microphone-state${microphoneOn ? ' active' : ''}`}>
            {microphoneOn ? <Mic size={14} /> : <MicOff size={14} />}
            {microphoneOn ? 'Microphone on' : status === 'arming' || phase === 'ready' ? 'Waiting for microphone' : 'Microphone off'}
          </span>
        )}
      </div>
      <div className="reactor-actions" role="group" aria-label="Voice and status controls">
          {phase === 'awaiting-permission' && <span>Allow microphone and speech access in macOS settings.</span>}
          {voiceUnavailable && state !== 'unavailable' && <span>Voice unavailable</span>}
          {canSetUp && <button onClick={() => void configureVoice(true)} disabled={changingVoice}>Set up voice</button>}
          {!shuttingDown && (nativeVoice?.enabled || microphoneOn || status === 'arming') && (
            <button className="mic-toggle" aria-label="Turn microphone off" title="Turn microphone off"
              onClick={() => void configureVoice(false)}><MicOff size={17} aria-hidden="true" /></button>
          )}
          {!shuttingDown && (state === 'unavailable' || voiceUnavailable) && <Link to="/settings/diagnostics">Diagnostics</Link>}
      </div>
    </div>
  );
}
