import { useEffect, useState } from 'react';
import type { NativeHostedState } from '../../types/native';
import { Panel } from '../ui/Panel';

export function HostedConversationSettings() {
  const native = window.jarvisNative;
  const [status, setStatus] = useState<NativeHostedState>();
  const [working, setWorking] = useState(false);
  const [failed, setFailed] = useState(false);
  const test = status?.test;
  const available = status?.available;

  useEffect(() => {
    if (!native?.hostedStatus) return;
    let disposed = false;
    const refresh = async () => {
      try {
        const snapshot = await native.hostedStatus?.();
        if (!disposed) { setStatus(snapshot); setFailed(false); }
      } catch {
        if (!disposed) setFailed(true);
      }
    };
    void refresh();
    const timer = available ? window.setInterval(refresh, 1000) : undefined;
    return () => { disposed = true; window.clearInterval(timer); };
  }, [native, available]);

  if (!native?.hostedStatus) return null;
  const change = async (action?: () => Promise<NativeHostedState>) => {
    if (!action) return;
    setWorking(true);
    try { setStatus(await action()); setFailed(false); }
    catch { setFailed(true); }
    finally { setWorking(false); }
  };

  return <Panel title="Hosted conversation">
    <p role="status">{failed ? 'Hosted conversation unavailable.' : status?.message ?? 'Checking availability…'}</p>
    {status?.expiresAt && <p>Attempts left: {status.remaining} · Expires at {new Date(status.expiresAt).toLocaleTimeString()}</p>}
    {available && <>
      <p>{status?.storageCheck ? 'Chat can check Keychain with a synthetic marker only. No NVIDIA requests.' : status?.localCheck ? 'The local check does not access Keychain or send messages.' :
        test ? 'Offline Test mode only. No text is sent to NVIDIA.' :
        'NVIDIA access requires your approval. Only typed messages and up to three completed exchanges from this conversation are shared.'}</p>
      <button type="button" className="secondary-button" disabled={working || !status?.canOpen || status.pending}
        onClick={() => {
          if ((status?.localCheck && !status.storageCheck) || test) void change(native.openHosted);
          else window.location.hash = '/chat';
        }}>{status?.localCheck ? 'Check NVIDIA setup' : test ? (status?.active ? 'Show Test conversation' : 'Start Test conversation') :
          'Review NVIDIA access in Chat'}</button>
      {(status?.active || status?.pending) && <button type="button" className="secondary-button"
        onClick={() => void change(native.revokeHosted)}>{status?.localCheck ? 'Cancel check' : test ? 'Revoke Test authorization' : 'End NVIDIA access'}</button>}
    </>}
  </Panel>;
}
