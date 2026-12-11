import { useMemo, useState, type CSSProperties } from "react";
import { readReactorMotionPreference } from "../../app/reactor-motion-preference";
import { useVoiceRuntime } from "../../app/voice-runtime";
import { usePlatformEvents } from "../../hooks/usePlatformEvents";
import { useJarvisStore } from "../../stores/use-jarvis-store";
import { JarvisRuntimePanel } from "./JarvisRuntimePanel";
import { missionActivity, resolveReactorState } from "./reactor-state";

export function ReactorCore({ compact = false }: { compact?: boolean }) {
  const activity = useJarvisStore((state) => state.reactorMode);
  const interrupted = useJarvisStore((state) => state.reactorInterrupted);
  const { nativeVoice, supported, status, armed, awake, audioLevel, playbackLevel } = useVoiceRuntime();
  const [reduceMotion] = useState(readReactorMotionPreference);
  const { events } = usePlatformEvents();
  const mission = useMemo(() => missionActivity(events), [events]);
  const mode = resolveReactorState({
    desktop: nativeVoice?.desktopState ?? (supported ? 'Initializing systems' : undefined),
    voice: status, armed, awake, wakeListening: nativeVoice?.phase === 'listening', activity, mission, interrupted,
  });
  const level = mode === 'speaking' ? playbackLevel : mode === 'listening' && armed ? audioLevel : 0;

  return (
    <div className={`reactor-wrap${compact ? " compact" : ""}`} data-reactor-state={mode}
      data-reduced-motion={reduceMotion || undefined}>
      <div className="reactor-visual" aria-hidden="true" style={{ '--reactor-level': level } as CSSProperties}>
        <div className="reactor-grid" />
        <svg className="reactor-instrument" viewBox="0 0 480 480" fill="none" focusable="false">
          <path className="instrument-guides" d="M240 12v44m0 368v44M12 240h44m368 0h44M89 89l28 28m246 246 28 28m0-302-28 28M117 363l-28 28" />
          <circle className="instrument-guides" cx="240" cy="240" r="184" />
          <circle className="instrument-ticks" cx="240" cy="240" r="172" pathLength="360" strokeDasharray="1 5" />
          <circle className="instrument-ring" cx="240" cy="240" r="154" pathLength="360" strokeDasharray="53 7 20 10" />
          <circle className="instrument-guides" cx="240" cy="240" r="139" />
          <circle className="instrument-progress" cx="240" cy="240" r="124" pathLength="360" strokeDasharray="61 29" />
          <circle className="instrument-ticks" cx="240" cy="240" r="109" pathLength="360" strokeDasharray="1 11" />
          <path className="instrument-cage" d="M240 155l74 42v86l-74 42-74-42v-86z" />
          <circle className="instrument-cage" cx="240" cy="240" r="63" />
          <circle className="instrument-energy" cx="240" cy="240" r="40" />
          <circle className="instrument-core" cx="240" cy="240" r="11" />
        </svg>
      </div>
      <JarvisRuntimePanel state={mode} />
    </div>
  );
}
