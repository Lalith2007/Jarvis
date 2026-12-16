import { useEffect, useState } from 'react';
import type { NativeHostedState } from '../../types/native';
import { Panel } from '../ui/Panel';

export function HostedConversationSettings() {
  const native = window.jarvisNative;
  const [status, setStatus] = useState<NativeHostedState>();
  const [working, setWorking] = useState(false);
  const [failed, setFailed] = useState(false);
  const test = status?.test;

  useEffect(() => {
    if (!native?.hostedStatus) return;
    let disposed = false;
    const refresh = async () => {
      try {
        const snapshot = await native.hostedStatus?.();
        if (!disposed) setStatus(snapshot);
      } catch {
        if (!disposed) setFailed(true);
      }
    };
    void refresh();
    const timer = test ? window.setInterval(refresh, 1000) : undefined;
    return () => { disposed = true; window.clearInterval(timer); };
  }, [native, test]);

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
    {test && <>
      <p>Offline Test mode only. No text is sent to NVIDIA.</p>
      <button type="button" className="secondary-button" disabled={working || status?.pending}
        onClick={() => void change(native.openHosted)}>{status?.active ? 'Show Test conversation' : 'Start Test conversation'}</button>
      {(status?.active || status?.pending) && <button type="button" className="secondary-button"
        onClick={() => void change(native.revokeHosted)}>Revoke Test authorization</button>}
    </>}
  </Panel>;
}
