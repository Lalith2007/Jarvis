import { createContext, useContext } from 'react';
import type { useJarvisVoiceRuntime } from '../hooks/use-jarvis-voice-runtime';

export const VoiceRuntimeContext = createContext<ReturnType<typeof useJarvisVoiceRuntime> | null>(null);

export function useVoiceRuntime() {
  const runtime = useContext(VoiceRuntimeContext);
  if (!runtime) throw new Error('Voice runtime provider is missing');
  return runtime;
}
