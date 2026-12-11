import { useEffect, useState } from "react";
import { TerminalSquare } from "lucide-react";
import { usePlatformEvents } from "../../hooks/usePlatformEvents";
import { useDiagnostics } from "../../hooks/useDashboard";
import { useVoiceRuntime } from "../../app/voice-runtime";
import { useJarvisStore } from "../../stores/use-jarvis-store";
import type { OwnedService } from "../../types/native";

export function DiagnosticsPanel() {
  const { events } = usePlatformEvents();
  const { data } = useDiagnostics();
  const { nativeVoice, error } = useVoiceRuntime();
  const voiceError = useJarvisStore(state => state.voiceErrorDetails);

  const decision = events.findLast((event) => event.event_type === "AthenaCompleted");
  const primaryModel = decision?.payload?.primary_model;
  const model = typeof primaryModel === "string" ? primaryModel : "None";
  const lastDuration = events.findLast((event) =>
    event.event_type === "AthenaCompleted" && event.duration_ms != null,
  )?.duration_ms;
  const sessionInfo = {
    sessionId: events.findLast((event) => Boolean(event.session_id))?.session_id ?? "None",
    missionId: events.findLast((event) => Boolean(event.mission_id))?.mission_id ?? "None",
    model,
    provider: decision ? (typeof model === "string" && model.includes("/") ? model.split("/")[0] : "unknown") : "None",
    latency: lastDuration == null ? "None" : `${lastDuration} ms`,
  };

  const [ownedServices, setOwnedServices] = useState<OwnedService[] | null>(null);
  const [wakeState, setWakeState] = useState<any>({
    listener_running: "Unknown",
    microphone_permission: "Unknown",
    speech_permission: "Unknown",
    audio_engine_running: "Unknown",
    wake_model_loaded: "Unknown",
    audio_heartbeat_age_ms: null,
    last_confidence: null,
    threshold: null,
    last_detected_phrase: "None",
    last_activation: "None",
    ipc_sent: "None",
    ipc_received: "None",
    window_activation: "None",
    last_error: null,
  });

  useEffect(() => {
    const native = window.jarvisNative;
    if (native?.getWakeDiagnostics) {
      let active = true;
      const refresh = () => {
        native.getWakeDiagnostics().then(snapshot => { if (active) setWakeState(snapshot); }).catch(() => {});
        native.ownedServices?.().then(services => { if (active) setOwnedServices(services); })
          .catch(() => { if (active) setOwnedServices(null); });
      };
      refresh();
      
      const unsubscribe = native.onNativeCommand?.((payload: any) => {
        if (payload.type === "wake-diagnostics") {
          setWakeState(payload.data);
        }
      });
      
      // Local polling keeps heartbeat age and owned child status current.
      const interval = window.setInterval(refresh, 1000);
      return () => {
        active = false;
        unsubscribe?.();
        window.clearInterval(interval);
      };
    }
  }, []);

  const getStatusColor = (val: string | null | undefined, successVals: string[] = ["Yes", "Granted", "success"]) => {
    if (!val || val === "Unknown" || val === "None") return "inherit";
    if (successVals.includes(val)) return "#4ade80"; // green
    if (val === "No" || val.startsWith("Denied") || val === "failure") return "#ef4444"; // red
    return "#facc15"; // yellow
  };

  return (
    <div className="diagnostics-panel panel">
      <div className="panel-header">
        <div className="panel-title">
          <TerminalSquare size={14} />
          <b>Developer Diagnostics</b>
        </div>
      </div>
      <div className="panel-content">
        <div className="mini-list">
          <div><span>Backend</span><b>{data?.system ? "Connected" : "Offline"}</b></div>
          {nativeVoice && <>
            <div><span>Desktop readiness</span><b>{nativeVoice.desktopState}</b></div>
            <div><span>Protected voice binding</span><b>{nativeVoice.available ? "Verified" : "Unavailable"}</b></div>
            <div><span>Voice setup</span><b>{nativeVoice.phase}</b></div>
            <div><span>Voice service</span><b>{nativeVoice.message}</b></div>
            <div><span>Runtime mode</span><b>{nativeVoice.fixture ? "Local fixture — no hosted inference" : "Standard"}</b></div>
          </>}
          {error && <div><span>Voice error</span><b>{error}</b></div>}
          {voiceError && <div><span>{voiceError.stage}</span><b>
            {[voiceError.reason, voiceError.exception, voiceError.latency == null ? null : `${voiceError.latency} ms`].filter(Boolean).join(" · ")}
          </b></div>}
          <div><span>Event Bus</span><b>{events.length > 0 ? "Active" : "Waiting"}</b></div>
          <div><span>Session ID</span><b>{sessionInfo.sessionId}</b></div>
          <div><span>Mission ID</span><b>{sessionInfo.missionId}</b></div>
          <div><span>Model</span><b>{sessionInfo.model}</b></div>
          <div><span>Provider</span><b>{sessionInfo.provider}</b></div>
          <div><span>Athena Latency</span><b>{sessionInfo.latency}</b></div>
          <div><span>Total Events</span><b>{events.length}</b></div>
        </div>

        {window.jarvisNative?.ownedServices && <section aria-label="Owned services">
          <div className="panel-title" style={{ marginTop: 15, marginBottom: 10 }}><b>Owned services</b></div>
          <div className="mini-list">
            {ownedServices === null ? <div><span>Process status</span><b>Unavailable</b></div> :
              ownedServices.map(({ name, state, pid }) => <div key={name}>
                <span>{name}</span><b>{state}{pid === undefined ? '' : ` · PID ${pid}`}</b>
              </div>)}
          </div>
        </section>}
        <div className="panel-title" style={{ marginTop: 15, marginBottom: 10 }}>
          <TerminalSquare size={14} />
          <b>Wake Diagnostics</b>
        </div>
        <div className="mini-list">
          <div><span>Listener</span><b style={{ color: getStatusColor(wakeState.listener_running) }}>{wakeState.listener_running}</b></div>
          <div><span>Mic Permission</span><b style={{ color: getStatusColor(wakeState.microphone_permission) }}>{wakeState.microphone_permission}</b></div>
          <div><span>Speech Permission</span><b style={{ color: getStatusColor(wakeState.speech_permission) }}>{wakeState.speech_permission}</b></div>
          <div><span>Audio Engine</span><b style={{ color: getStatusColor(wakeState.audio_engine_running) }}>{wakeState.audio_engine_running}</b></div>
          <div><span>Wake Model</span><b style={{ color: getStatusColor(wakeState.wake_model_loaded) }}>{wakeState.wake_model_loaded}</b></div>
          
          <div>
            <span>Heartbeat Age</span>
            <b style={{ color: (wakeState.audio_heartbeat_age_ms ?? 99999) < 10000 ? "#4ade80" : "#ef4444" }}>
              {wakeState.audio_heartbeat_age_ms != null ? `${wakeState.audio_heartbeat_age_ms} ms` : "None"}
            </b>
          </div>
          
          <div><span>Last Phrase</span><b>{wakeState.last_detected_phrase}</b></div>
          <div><span>Last Confidence</span><b>{wakeState.last_confidence ?? "None"}</b></div>
          <div><span>Threshold</span><b>{wakeState.threshold ?? "None"}</b></div>
          
          <div><span>IPC Sent</span><b>{wakeState.ipc_sent ? new Date(wakeState.ipc_sent).toLocaleTimeString() : "None"}</b></div>
          <div><span>IPC Received</span><b>{wakeState.ipc_received ? new Date(wakeState.ipc_received).toLocaleTimeString() : "None"}</b></div>
          <div><span>Window Activation</span><b>{wakeState.window_activation ? new Date(wakeState.window_activation).toLocaleTimeString() : "None"}</b></div>
          
          {wakeState.last_error && (
            <div style={{ color: "#ef4444", marginTop: 5, fontSize: "0.85em", wordBreak: "break-all" }}>
              Error: {wakeState.last_error}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
