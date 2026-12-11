import axios from "axios";
import { FrontendConfig } from "../config";
import { platformEventBus } from "./platformEvents";


// Electron supplies its backend origin; browser development uses the Vite proxy.
const baseURL = FrontendConfig.API_BASE;
const sessionTokenHeader = "X-Jarvis-Session-Token";
const sessionIdHeader = "X-Jarvis-Session-Id";
// Browser development only. Electron owns all of its credentials in main.
const sessionTokens = new Map<string, string>();
let activeSessionId: string | undefined;

function rememberSession(sessionId: string, credential: string | null) {
  if (!sessionId) return;
  if (credential) {
    sessionTokens.delete(sessionId);
    if (sessionTokens.size >= 128) {
      const oldest = sessionTokens.keys().next().value;
      if (oldest) sessionTokens.delete(oldest);
    }
    sessionTokens.set(sessionId, credential);
  }
  activeSessionId = sessionId;
  platformEventBus.setSession(sessionId);
}

export type PlaybackOutcome = "played" | "failed" | "interrupted";
type Acknowledge = (outcome: PlaybackOutcome) => void;
export interface DeliveryScope {
  session_id: string;
  mission_id: string;
  delivery_id: string;
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export function observeVoice(stage: string, status: string, scope?: Partial<DeliveryScope>,
                             detail?: { latency_ms?: number; http_status?: number; error_type?: string }) {
  window.jarvisNative?.logRuntime?.({ event: 'voice-observation', ...scope, ...detail, stage, status });
}

function receiveNativeVoice(payload: { type: string; session_id?: unknown; mission_id?: unknown; delivery_id?: unknown; content: unknown },
                            expectedSession: string | undefined,
                            play?: (wav: string, ack: Acknowledge, scope: DeliveryScope) => void) {
  const { session_id, mission_id, delivery_id, content } = payload;
  if (typeof session_id !== 'string' || session_id !== expectedSession || payload.type !== 'voice' ||
      typeof mission_id !== 'string' || !uuid.test(mission_id) ||
      typeof delivery_id !== 'string' || !uuid.test(delivery_id)) {
    observeVoice('Audio stream', 'rejected', { session_id: expectedSession });
    return false;
  }
  const scope = { session_id, mission_id, delivery_id };
  const wav = content && typeof content === 'object' && 'wav_base64' in content && content.wav_base64;
  if (typeof wav !== 'string' || !wav || !play) {
    observeVoice('Audio stream', 'rejected', scope);
    acknowledge(scope, 'failed');
    return false;
  }
  rememberSession(session_id, null);
  observeVoice('Audio stream', 'success', scope);
  play(wav, outcome => acknowledge(scope, outcome), scope);
  return true;
}

function acknowledge(payload: { session_id?: unknown; mission_id?: unknown; delivery_id?: unknown },
                     outcome: PlaybackOutcome | "received") {
  const { session_id, mission_id, delivery_id } = payload;
  if (typeof session_id !== "string" || typeof mission_id !== "string" || typeof delivery_id !== "string") return;
  void api.post(`/mission/${encodeURIComponent(mission_id)}/delivery/${encodeURIComponent(delivery_id)}/ack`,
    { outcome }, { headers: scopeHeaders(session_id), timeout: 5000 }).then(response => {
    if (outcome !== 'received') observeVoice('Playback acknowledgment', 'success', { session_id, mission_id, delivery_id },
      { http_status: response.status });
  }).catch(error => {
    if (outcome !== 'received') observeVoice('Playback acknowledgment', 'rejected', { session_id, mission_id, delivery_id },
      { http_status: axios.isAxiosError(error) ? error.response?.status : undefined });
    console.warn("Delivery acknowledgement unavailable");
  });
}

function scopeHeaders(sessionId: string): Record<string, string> {
  const token = !window.jarvisNative && sessionTokens.get(sessionId);
  return { [sessionIdHeader]: sessionId, ...(token ? { [sessionTokenHeader]: token } : {}) };
}

const api = axios.create({
  baseURL,
  timeout: 60_000,
  headers: { "Content-Type": "application/json" },
});

/** Blocking chat — preserved for backward compatibility. */
export async function sendChatMessage(message: string): Promise<string> {
  const sessionId = await window.jarvisNative?.openSession();
  if (sessionId) platformEventBus.setSession(sessionId);
  const { data } = await api.post<{ response: string }>("/chat", { message, session_id: sessionId }, {
    headers: sessionId ? { [sessionIdHeader]: sessionId } : {},
  });
  return data.response;
}

export interface ChatStreamCallbacks {
  onChunk: (chunk: string) => void;
  onDone: (sessionId: string) => void;
  onError: (error: string) => void;
  onAudio?: (audioBase64: string, text: string, acknowledgePlayback: Acknowledge, scope?: DeliveryScope) => void;
  onAudioUnavailable?: () => void;
}

/**
 * Streaming chat via Server-Sent Events.
 *
 * Opens a POST /api/chat/stream request and calls callbacks as tokens arrive.
 * Returns a cancel function that aborts the request.
 */
export async function transcribeAudio(audioBase64: string, sessionId: string, signal: AbortSignal): Promise<string> {
  const { data } = await api.post<{ text: string }>(
    "/voice/transcribe", 
    { audio_base64: audioBase64 },
    { timeout: 50_000, signal, headers: scopeHeaders(sessionId) }
  );
  return data.text;
}

export function sendChatMessageStream(
  message: string,
  callbacks: ChatStreamCallbacks,
  metadata?: Record<string, unknown>,
  transport: string = "text",
): () => void {
  const controller = new AbortController();

  const streamURL = `${baseURL}/chat/stream`;
  const native = window.jarvisNative;
  let sessionId = typeof metadata?.session_id === 'string' ? metadata.session_id : undefined;
  async function openStream(): Promise<Response> {
    const headers = new Headers({ "Content-Type": "application/json" });
    if (native) {
      sessionId ??= await native.openSession();
      if (controller.signal.aborted) throw new DOMException("Request cancelled", "AbortError");
      headers.set(sessionIdHeader, sessionId);
      platformEventBus.setSession(sessionId);
    } else if (sessionId) {
      const token = sessionTokens.get(sessionId);
      if (token) headers.set(sessionTokenHeader, token);
    }
    return fetch(streamURL, {
      method: "POST",
      headers,
      body: JSON.stringify({ message, transport, ...metadata, session_id: sessionId }),
      redirect: "error",
      signal: controller.signal,
    });
  }

  openStream().then(async (res) => {
      if (!res.ok || !res.body) {
        callbacks.onError(`HTTP ${res.status}`);
        return;
      }

      const credential = native ? null : res.headers.get(sessionTokenHeader);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          callbacks.onError("Stream closed without a terminal event");
          return;
        }
        buffer += decoder.decode(value, { stream: true });

        // SSE format: "data: <json>\n\n"
        const lines = buffer.split("\n\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const payload = JSON.parse(line.slice(6));
            if (payload.type === "chunk") {
              callbacks.onChunk(payload.content);
            } else if (payload.type === "done") {
              const sessionId = payload.session_id ?? "";
              rememberSession(sessionId, credential);
              callbacks.onDone(sessionId);
              acknowledge(payload, "received");
              await reader.cancel();
              return;
            } else if (payload.type === "error") {
              callbacks.onError(payload.content);
              await reader.cancel();
              return;
            } else if (payload.type === "audio_unavailable") {
              observeVoice('Audio stream', 'unavailable', { session_id: sessionId, mission_id: payload.mission_id, delivery_id: payload.delivery_id });
              callbacks.onAudioUnavailable?.();
            } else if (payload.type === "voice" || payload.type === "audio") {
              if (controller.signal.aborted) return;
              if (native) {
                const play = callbacks.onAudio;
                if (!receiveNativeVoice(payload, sessionId, play && ((wav, ack, scope) => play(wav, '', ack, scope))) && play) {
                  callbacks.onAudioUnavailable?.();
                }
                continue;
              }
              const audioSession = typeof payload.session_id === "string" ? payload.session_id : "";
              rememberSession(audioSession, credential);
              if (callbacks.onAudio) {
                try {
                  let contentObj = typeof payload.content === "string" ? JSON.parse(payload.content) : payload.content;
                  
                  // Handle MCP capability execution wrapper which nests the result inside `output`
                  if (contentObj.output) {
                     let rawOutput = contentObj.output;
                     // MCP `call_tool` returns { content: [{ type: "text", text: "..." }] }
                     if (rawOutput.content && Array.isArray(rawOutput.content) && rawOutput.content.length > 0) {
                         rawOutput = rawOutput.content[0].text;
                     }
                     const outputObj = typeof rawOutput === "string" ? JSON.parse(rawOutput) : rawOutput;
                     contentObj = { ...contentObj, ...outputObj };
                  }

                  const base64 = contentObj.wav_base64 || contentObj.audio_base64;
                  if (!base64) {
                    console.error("[Voice Trace] audio_base64 / wav_base64 missing in payload");
                    sendVoiceTrace({ stage: "Frontend Parse Error", error_message: "Missing base64" });
                    acknowledge(payload, "failed");
                  } else {
                    callbacks.onAudio(base64, contentObj.text || "", outcome => acknowledge(payload, outcome));
                  }
                } catch {
                  acknowledge(payload, "failed");
                  sendVoiceTrace({ stage: "Frontend Parse Error", status: "failed" });
                }
              } else acknowledge(payload, "failed");
            }
          } catch {
            // ignore malformed SSE lines
          }
        }
      }
    })
    .catch((err) => {
      if (err.name !== "AbortError") {
        callbacks.onError(err.message ?? "Stream failed");
      }
    });

  return () => controller.abort();
}

export { api };

export interface WakeStreamCallbacks {
  onChunk: (chunk: string) => void;
  onAudio: (audioBase64: string, acknowledgePlayback: Acknowledge, scope?: DeliveryScope) => void;
  onAudioUnavailable?: () => void;
  onDone: (sessionId: string) => void;
  onSkip: (sessionId?: string) => void;
  onError: (error: string) => void;
}

/**
 * Triggers the autonomous wake greeting pipeline.
 *
 * POST /api/system/wake returns an SSE stream. Athena decides whether
 * to greet — if it skips, onSkip fires. If it greets, audio arrives
 * through the standard voice pipeline.
 */
export function triggerWakeGreeting(callbacks: WakeStreamCallbacks, existingSessionId?: string): () => void {
  const controller = new AbortController();

  const wakeURL = `${baseURL}/system/wake`;

  const native = window.jarvisNative;
  let wakeSessionId = existingSessionId;
  async function openWake() {
    wakeSessionId ??= await native?.openSession();
    if (controller.signal.aborted) throw new DOMException('Wake cancelled', 'AbortError');
    if (native && wakeSessionId) platformEventBus.setSession(wakeSessionId);
    observeVoice('Audio stream', 'started', { session_id: wakeSessionId });
    return fetch(wakeURL, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(wakeSessionId ? scopeHeaders(wakeSessionId) : {}) },
      redirect: "error",
      signal: controller.signal,
    });
  }
  openWake()
    .then(async (res) => {
      if (!res.ok || !res.body) {
        observeVoice('Audio stream', 'rejected', { session_id: wakeSessionId }, { http_status: res.status });
        callbacks.onError(`HTTP ${res.status}`);
        return;
      }
      if (!res.headers.get("Content-Type")?.startsWith("text/event-stream")) {
        const data = await res.json().catch(() => null);
        const disabled = data?.status === 'disabled';
        observeVoice('Audio stream', disabled ? 'skipped' : 'rejected', { session_id: wakeSessionId });
        if (disabled) callbacks.onSkip();
        else callbacks.onError("Unexpected wake response");
        return;
      }

      const credential = native ? null : res.headers.get(sessionTokenHeader);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (controller.signal.aborted) return;
        if (done) {
          observeVoice('Audio stream', 'failed', { session_id: wakeSessionId });
          callbacks.onError("Wake stream closed without a terminal event");
          return;
        }
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const payload = JSON.parse(line.slice(6));
            if (payload.type === "chunk") {
              callbacks.onChunk(payload.content);
            } else if (payload.type === "done" || payload.type === "error" || payload.type === "skip") {
              const sessionId = typeof payload.session_id === "string" ? payload.session_id : "";
              rememberSession(sessionId, credential);
              if (payload.type === "done") {
                callbacks.onDone(sessionId);
                acknowledge(payload, "received");
              } else {
                observeVoice('Audio stream', payload.type === 'skip' ? 'skipped' : 'failed',
                  { session_id: wakeSessionId, mission_id: payload.mission_id });
                if (payload.type === 'skip') callbacks.onSkip(sessionId);
                else callbacks.onError(payload.content);
              }
              await reader.cancel();
              return;
            } else if (payload.type === "audio_unavailable") {
              observeVoice('Audio stream', 'unavailable', { session_id: wakeSessionId, mission_id: payload.mission_id, delivery_id: payload.delivery_id });
              callbacks.onAudioUnavailable?.();
            } else if (payload.type === "voice" || payload.type === "audio") {
              if (controller.signal.aborted) return;
              if (native) {
                if (!receiveNativeVoice(payload, wakeSessionId, callbacks.onAudio)) callbacks.onAudioUnavailable?.();
                continue;
              }
              const sessionId = typeof payload.session_id === "string" ? payload.session_id : "";
              rememberSession(sessionId, credential);
              try {
                let contentObj = typeof payload.content === "string"
                  ? JSON.parse(payload.content) : payload.content;
                if (contentObj.output) {
                  let rawOutput = contentObj.output;
                  if (rawOutput.content && Array.isArray(rawOutput.content) && rawOutput.content.length > 0) {
                    rawOutput = rawOutput.content[0].text;
                  }
                  const outputObj = typeof rawOutput === "string" ? JSON.parse(rawOutput) : rawOutput;
                  contentObj = { ...contentObj, ...outputObj };
                }
                const base64 = contentObj.wav_base64 || contentObj.audio_base64;
                if (base64) {
                  callbacks.onAudio(base64, outcome => acknowledge(payload, outcome));
                } else acknowledge(payload, "failed");
              } catch {
                acknowledge(payload, "failed");
                sendVoiceTrace({ stage: "Frontend Parse Error", status: "failed" });
              }
            }
          } catch {
            // ignore malformed SSE
          }
        }
      }
    })
    .catch((err) => {
      observeVoice('Audio stream', err.name === 'AbortError' ? 'cancelled' : 'failed', { session_id: wakeSessionId });
      if (err.name !== "AbortError") callbacks.onError(err.message ?? "Wake stream failed");
    });

  return () => controller.abort();
}

export interface VoiceTracePayload {
  stage: string;
  status?: string;
  latency_ms?: number;
  mission_id?: string;
  capability_id?: string;
  details?: Record<string, any>;
  error_message?: string;
}

export function sendVoiceTrace({ stage, status, latency_ms, error_message }: VoiceTracePayload) {
  if (!activeSessionId) return;
  api.post("/diagnostics/voice_trace", { stage, status: status ?? (error_message ? "failed" : "success"), latency_ms }, {
    headers: scopeHeaders(activeSessionId),
  }).catch(() => console.warn("Voice observation unavailable"));
}
