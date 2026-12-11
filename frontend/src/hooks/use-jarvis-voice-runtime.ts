import { useCallback, useEffect, useRef, useState } from "react";
import { readIdleTimeout } from '../app/conversation-preferences';
import { observeVoice, sendChatMessageStream, transcribeAudio, sendVoiceTrace, triggerWakeGreeting, type DeliveryScope, type PlaybackOutcome } from "../services/jarvis-api";
import { useJarvisStore } from "../stores/use-jarvis-store";
import type { NativeVoiceState } from '../types/native';

type RuntimeStatus =
  | "offline"
  | "arming"
  | "armed"
  | "awake"
  | "listening"
  | "processing"
  | "speaking"
  | "error";

const SILENCE_TO_STANDBY_MS = 1_800;
const MAX_CAPTURE_MS = 30_000;
const PLAYBACK_TAIL_MS = 350;

function readAudioFrame(analyser: AnalyserNode, samples: Uint8Array<ArrayBuffer>) {
  analyser.getByteTimeDomainData(samples);
  let peak = 0;
  let sum = 0;
  for (const sample of samples) {
    const centered = Math.abs(sample - 128) / 128;
    peak = Math.max(peak, centered);
    sum += centered * centered;
  }
  return { peak, rms: Math.sqrt(sum / samples.length) };
}

function runtimeLog(event: string, details: Record<string, unknown> = {}) {
  window.jarvisNative?.logRuntime({ event, ...details });
}

export function useJarvisVoiceRuntime() {
  const [status, setStatus] = useState<RuntimeStatus>("offline");
  const [armed, setArmed] = useState(false);
  const supported = Boolean(window.jarvisNative?.voiceState);
  const [nativeVoice, setNativeVoice] = useState<NativeVoiceState | null>(null);
  const [changingVoice, setChangingVoice] = useState(false);

  const configureVoice = useCallback(async (enable: boolean) => {
    const native = window.jarvisNative;
    const action = enable ? native?.enableVoice : native?.disableVoice;
    if (!action) return;
    setChangingVoice(true);
    try {
      setNativeVoice(await action());
    } catch {
      setNativeVoice(previous => previous && { ...previous, phase: 'failed', message: 'The desktop voice control did not respond.' });
    } finally {
      setChangingVoice(false);
    }
  }, []);
  const [lastHeard, setLastHeard] = useState("");
  const [audioLevel, setAudioLevel] = useState(0);
  const [playbackLevel, setPlaybackLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [awake, setAwake] = useState(false);

  const setMode = useJarvisStore((state) => state.setReactorMode);
  const interruptReactor = useJarvisStore((state) => state.interruptReactor);
  const setRuntimeAwake = useJarvisStore((state) => state.setRuntimeAwake);
  const addMessage = useJarvisStore((state) => state.addMessage);
  const updateMessage = useJarvisStore((state) => state.updateMessage);
  const setVoiceErrorDetails = useJarvisStore((state) => state.setVoiceErrorDetails);

  const awakeRef = useRef(false);
  const armedRef = useRef(false);
  const statusRef = useRef<RuntimeStatus>("offline");
  const armingRef = useRef<AbortController | null>(null);
  
  const analyserRef = useRef<AnalyserNode | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioLoopRef = useRef<number | null>(null);
  
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<BlobPart[]>([]);
  
  const wakeCancelRef = useRef<(() => void) | null>(null);
  const chatCancelRef = useRef<(() => void) | null>(null);
  const transcriptionRef = useRef<AbortController | null>(null);
  const captureStartedAtRef = useRef(0);
  const lastAudioDiagnosticAtRef = useRef(0);
  const lastVoiceAtRef = useRef(0);
  const idleDeadline = useRef<number | null>(null);
  const speakingRef = useRef(false);
  const captureAfterRef = useRef(0);
  const submittingRef = useRef(false);
  const playbackRef = useRef<((outcome: PlaybackOutcome) => void) | null>(null);
  const interruptedContextRef = useRef<string | null>(null);
  const lastResponseRef = useRef<string>("");
  const sessionRef = useRef<string | undefined>(undefined);

  const updateStatus = useCallback((next: RuntimeStatus) => {
    statusRef.current = next;
    setStatus(next);
  }, []);

  const playAudio = useCallback(async (base64Audio: string, ack: (outcome: PlaybackOutcome) => void, scope?: DeliveryScope) => {
    if (scope && scope.session_id !== sessionRef.current) {
      observeVoice('Audio playback', 'rejected', scope);
      ack('interrupted');
      return;
    }
    playbackRef.current?.("interrupted");
    const receivedAt = performance.now();
    let playbackAt: number | undefined;
    let decoded = false;
    let context: AudioContext | undefined;
    let source: AudioBufferSourceNode | undefined;
    let levelTimer: number | undefined;
    const finish = (outcome: PlaybackOutcome) => {
      if (playbackRef.current !== finish) return;
      playbackRef.current = null;
      window.clearInterval(levelTimer);
      if (source) {
        source.onended = null; // stop() also fires ended; interruption must never report success.
        if (outcome !== "played") {
          try { source.stop(); } catch { /* not started */ }
        }
        source.disconnect();
      }
      if (playbackAt !== undefined) {
        setPlaybackLevel(0);
        if (outcome === 'interrupted') interruptReactor();
        // Half duplex: let the output buffer and room echo decay before recording.
        const outputMs = 1000 * ((context?.baseLatency ?? 0) + (context?.outputLatency ?? 0));
        captureAfterRef.current = performance.now() + Math.max(PLAYBACK_TAIL_MS, outputMs);
      }
      if (context) void context.close().catch(() => {});
      observeVoice('Audio playback', outcome, scope, { latency_ms: performance.now() - (playbackAt ?? receivedAt) });
      ack(outcome);
      if (outcome === 'failed') setError('Audio could not play.');
      sendVoiceTrace({ stage: "Audio Playback", status: outcome === "played" ? "success" : outcome });
      speakingRef.current = false;
      updateStatus(awakeRef.current ? "awake" : "offline");
      setMode(awakeRef.current ? "idle" : "offline");
    };
    playbackRef.current = finish;
    speakingRef.current = true;
    try {
      observeVoice('Audio decode', 'started', scope);
      const bytes = Uint8Array.from(window.atob(base64Audio), byte => byte.charCodeAt(0));
      context = new AudioContext();
      const buffer = await context.decodeAudioData(bytes.buffer);
      if (playbackRef.current !== finish) return;
      decoded = true;
      observeVoice('Audio decode', 'success', scope, { latency_ms: performance.now() - receivedAt });
      await context.resume();
      if (playbackRef.current !== finish) return;
      if (context.state !== "running") throw new Error("Audio context did not start");
      source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      source.onended = () => finish("played");
      source.start();
      playbackAt = performance.now();
      observeVoice('Audio playback', 'started', scope);
      updateStatus("speaking");
      setMode("speaking");
      sendVoiceTrace({ stage: "Audio Playback", status: "started" });
    } catch (error) {
      if (playbackRef.current === finish) observeVoice(decoded ? 'Audio playback' : 'Audio decode', 'failed', scope,
        { error_type: error instanceof Error ? error.name : undefined });
      finish("failed");
      return;
    }

    // Meter only this playback source. No microphone data and no change to the output path.
    try {
      const analyser = context.createAnalyser();
      analyser.fftSize = 512;
      source.connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      levelTimer = window.setInterval(() => {
        if (document.hidden) return;
        setPlaybackLevel(Math.min(1, readAudioFrame(analyser, samples).rms * 5));
      }, 50);
    } catch {
      // A presentation-only meter cannot fail playback or its receipt.
    }
  }, [interruptReactor, setMode, updateStatus]);

  const stopPlayback = useCallback(() => playbackRef.current?.("interrupted"), []);

  const bargeIn = useCallback(() => {
    sendVoiceTrace({ stage: "Barge-In", status: "started", details: { interrupted_response_length: lastResponseRef.current.length } });
    interruptedContextRef.current = lastResponseRef.current || null;
    stopPlayback();
    updateStatus("listening");
    setMode("listening");
    runtimeLog("barge-in", { interrupted_length: lastResponseRef.current.length });
  }, [stopPlayback, updateStatus, setMode]);

  const submitCommand = useCallback((text: string) => {
    if (!text.trim() || submittingRef.current) return;

    submittingRef.current = true;
    lastResponseRef.current = "";
    updateStatus("processing");

    setMode("thinking", "athena");

    const interrupted = interruptedContextRef.current;
    interruptedContextRef.current = null;

    const userId = crypto.randomUUID();
    const responseId = crypto.randomUUID();
    addMessage({ id: userId, role: "user", content: text, createdAt: new Date().toISOString(), status: "sent" });
    addMessage({ id: responseId, role: "assistant", content: "", createdAt: new Date().toISOString(), status: "sending" });

    let fullResponse = "";

    chatCancelRef.current = sendChatMessageStream(
      text,
      {
        onChunk: (chunk) => {
          fullResponse += chunk;
          lastResponseRef.current = fullResponse;
          updateMessage(responseId, { content: fullResponse });
        },
        onDone: (sessionId) => {
          chatCancelRef.current = null;
          if (sessionId && !window.jarvisNative) sessionRef.current = sessionId;
          updateMessage(responseId, { status: "sent" });
          submittingRef.current = false;
          if (!speakingRef.current && statusRef.current === "processing") {
             if (awakeRef.current) {
               updateStatus("awake");
               setMode("idle");
             } else {
               updateStatus("offline");
               setMode("offline");
             }
          }
        },
        onError: (err) => {
          chatCancelRef.current = null;
          updateMessage(responseId, { content: "I couldn't complete that request. Try again or check Settings → Diagnostics.", status: "error" });
          updateStatus("error");
          setMode("error");
          submittingRef.current = false;
          setVoiceErrorDetails({
            stage: "JARVIS Backend",
            reason: "Mission failed",
            exception: err
          });
        },
        onAudio: (audioBase64, _text, ack, scope) => { void playAudio(audioBase64, ack, scope); },
        onAudioUnavailable: () => updateMessage(responseId, { content: `${fullResponse}\n\nAudio unavailable.` }),
      },
      { session_id: sessionRef.current, interrupted_context: interrupted ?? undefined },
      "voice"
    );
  }, [addMessage, setMode, updateMessage, updateStatus, playAudio, setVoiceErrorDetails]);

  const handleAudioBlob = useCallback(async (blob: Blob) => {
    const sessionId = sessionRef.current;
    if (!awakeRef.current || !sessionId || transcriptionRef.current) return;
    if (!blob.size) {
      updateStatus("awake");
      setMode("idle");
      return;
    }
    const controller = new AbortController();
    transcriptionRef.current = controller;
    updateStatus("processing");
    try {
      const base64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = reject;
        reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
        reader.readAsDataURL(blob);
      });
      if (controller.signal.aborted) return;
      const start = performance.now();
      const text = await transcribeAudio(base64, sessionId, controller.signal);
      if (controller.signal.aborted) return;
      sendVoiceTrace({ stage: "POST /api/voice/transcribe", status: "success", latency_ms: performance.now() - start });
      setLastHeard(text);
      if (text.trim()) submitCommand(text);
      else {
        updateStatus("awake");
        setMode("idle");
      }
    } catch {
      if (controller.signal.aborted) return;
      sendVoiceTrace({ stage: "POST /api/voice/transcribe", status: "failed" });
      setVoiceErrorDetails({ stage: "Transcription", reason: "Audio could not be transcribed. You can type instead." });
      updateStatus("error");
      setMode("error");
    } finally {
      if (transcriptionRef.current === controller) transcriptionRef.current = null;
    }
  }, [submitCommand, setMode, setVoiceErrorDetails, updateStatus]);

  const wake = useCallback((initialCommand?: string) => {
    if (!armedRef.current || !sessionRef.current) return;
    if (!awakeRef.current) {
      sendVoiceTrace({ stage: "Wake Word", status: "success", details: { method: initialCommand ? "hotkey" : "native" } });
      awakeRef.current = true;
      setAwake(true);
      setRuntimeAwake(true);
      window.jarvisNative?.setWakeState(true);
      void window.jarvisNative?.showDashboard();

      setTimeout(() => {
        document.getElementById("chat-input")?.focus();
      }, 100);

      updateStatus("awake");
      setMode("idle");

      if (!initialCommand) {
        updateStatus('processing');
        const settleGreeting = () => {
          wakeCancelRef.current = null;
          if (!speakingRef.current && statusRef.current === 'processing') updateStatus('awake');
        };
        sendVoiceTrace({ stage: "Wake Greeting", status: "started" });
        wakeCancelRef.current = triggerWakeGreeting({
          onChunk: (text) => {
            addMessage({ id: crypto.randomUUID(), role: "assistant", content: text,
              createdAt: new Date().toISOString(), status: "sent" });
          },
          onAudio: (audioBase64, ack, scope) => { void playAudio(audioBase64, ack, scope); },
          onAudioUnavailable: () => setError('Voice unavailable. The greeting is shown as text.'),
          onDone: sessionId => {
            if (sessionId && !window.jarvisNative) sessionRef.current = sessionId;
            settleGreeting();
          },
          onSkip: sessionId => {
            if (sessionId && !window.jarvisNative) sessionRef.current = sessionId;
            settleGreeting();
            sendVoiceTrace({ stage: "Wake Greeting", status: "skipped" });
          },
          onError: (err) => {
            settleGreeting();
            setError(err);
            sendVoiceTrace({ stage: "Wake Greeting", status: "failed", error_message: err });
          },
        }, sessionRef.current);
      }
    }

    if (initialCommand) {
      window.setTimeout(() => {
        submitCommand(initialCommand);
      }, 850);
    }
  }, [addMessage, setMode, setRuntimeAwake, submitCommand, updateStatus, playAudio]);

  const processAudioFrame = useCallback(function tick() {
    const analyser = analyserRef.current;
    if (!analyser) return;
    const audioContext = audioContextRef.current;

    if (audioContext?.state === "suspended") {
      void audioContext.resume();
    }

    const { peak, rms } = readAudioFrame(analyser, new Uint8Array(analyser.fftSize));
    setAudioLevel(Math.min(1, rms * 7));

    const now = Date.now();
    
    if (window.jarvisNative && now - lastAudioDiagnosticAtRef.current > 5_000) {
      lastAudioDiagnosticAtRef.current = now;
      runtimeLog("audio-monitor", {
        peak: Number(peak.toFixed(3)),
        rms: Number(rms.toFixed(3)),
        level: Number(Math.min(1, rms * 7).toFixed(3)),
        status: statusRef.current,
        audioState: audioContext?.state ?? "unknown",
      });
    }

    if (awakeRef.current && sessionRef.current && !speakingRef.current && !submittingRef.current
        && performance.now() >= captureAfterRef.current
        && !wakeCancelRef.current && !transcriptionRef.current && statusRef.current !== "processing") {
      if (mediaRecorderRef.current?.state === 'inactive' && rms <= 0.025) {
        const tick = performance.now();
        idleDeadline.current ??= tick + readIdleTimeout() * 1000;
        if (tick >= idleDeadline.current) {
          idleDeadline.current = null;
          void window.jarvisNative?.endVoiceSession?.();
        }
      } else {
        idleDeadline.current = null;
      }
      if (mediaRecorderRef.current?.state === "recording" && now - captureStartedAtRef.current >= MAX_CAPTURE_MS) {
        updateStatus("processing");
        mediaRecorderRef.current.stop();
      } else if (rms > 0.025) {
        lastVoiceAtRef.current = now;
        if (mediaRecorderRef.current?.state === "inactive") {
          updateStatus("listening");
          setMode("listening");
          
          sendVoiceTrace({ stage: "VAD Speech Detected", status: "started" });
          audioChunksRef.current = [];
          captureStartedAtRef.current = now;
          mediaRecorderRef.current.start();
        }
      } else if (now - lastVoiceAtRef.current > SILENCE_TO_STANDBY_MS && statusRef.current === "listening") {
        updateStatus("awake");
        setMode("idle");
        
        if (mediaRecorderRef.current && mediaRecorderRef.current.state === "recording") {
             sendVoiceTrace({ stage: "Microphone Capture", status: "success" });
             updateStatus("processing");
             mediaRecorderRef.current.stop();
             runtimeLog("media-recorder-stopped-silence");
        }
      }
    } else {
      idleDeadline.current = null;
    }
  }, [setMode, updateStatus]);

  const arm = useCallback(async () => {
    const native = window.jarvisNative;
    if (!native || armingRef.current || armedRef.current) return;
    const controller = new AbortController();
    armingRef.current = controller;
    let stream: MediaStream | undefined;
    let context: AudioContext | undefined;
    setError(null);
    updateStatus("arming");
    try {
      const sessionId = await native.voiceSession().catch(() => {
        throw new Error("Approve Local Voice Input from the desktop tray first.");
      });
      if (controller.signal.aborted) return;
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (controller.signal.aborted) return;
      runtimeLog("microphone-granted");
      context = new AudioContext();
      await context.resume();
      if (controller.signal.aborted) return;
      const analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.18;
      const source = context.createMediaStreamSource(stream);
      source.connect(analyser);

      // Setup MediaRecorder
      const mr = new MediaRecorder(stream, {
        mimeType: "audio/webm;codecs=opus",
        audioBitsPerSecond: 128_000,
      });
      mr.ondataavailable = (e) => {
         if (e.data.size > 0) {
            audioChunksRef.current.push(e.data);
         }
      };
      mr.onstop = () => {
         const blob = new Blob(audioChunksRef.current, { type: mr.mimeType });
        audioChunksRef.current = [];
        void handleAudioBlob(blob);
      };
      sessionRef.current = sessionId;
      mediaStreamRef.current = stream;
      audioContextRef.current = context;
      analyserRef.current = analyser;
      mediaRecorderRef.current = mr;
      armedRef.current = true;
      setArmed(true);
      updateStatus("armed");
      setMode("offline");
      if (audioLoopRef.current) window.clearInterval(audioLoopRef.current);
      audioLoopRef.current = window.setInterval(processAudioFrame, 50);
      runtimeLog("audio-loop-started", { intervalMs: 50 });
    } catch (caught) {
      if (controller.signal.aborted) return;
      const message = caught instanceof Error ? caught.message : "Microphone permission denied.";
      runtimeLog('microphone-error');
      void native.endVoiceSession?.();
      setError(message);
      updateStatus("error");
      setMode("error");
    } finally {
      if (!armedRef.current || controller.signal.aborted) {
        stream?.getTracks().forEach(track => track.stop());
        if (context) void context.close().catch(() => {});
      }
      if (armingRef.current === controller) armingRef.current = null;
    }
  }, [processAudioFrame, setMode, updateStatus, handleAudioBlob]);

  const sleep = useCallback(() => {
    awakeRef.current = false;
    setAwake(false);
    setRuntimeAwake(false);
    window.jarvisNative?.setWakeState(false);
    stopPlayback();
    chatCancelRef.current?.();
    chatCancelRef.current = null;
    transcriptionRef.current?.abort();
    transcriptionRef.current = null;
    submittingRef.current = false;
    if (wakeCancelRef.current) {
      wakeCancelRef.current();
      wakeCancelRef.current = null;
    }
    updateStatus(armedRef.current ? "armed" : "offline");
    setMode("offline");
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === "recording") {
        mediaRecorderRef.current.stop();
    }
  }, [setMode, setRuntimeAwake, stopPlayback, updateStatus]);

  const releaseCapture = useCallback(() => {
    armingRef.current?.abort();
    armingRef.current = null;
    armedRef.current = false;
    const recorder = mediaRecorderRef.current;
    if (recorder) {
      recorder.onstop = null;
      recorder.ondataavailable = null;
      if (recorder.state !== "inactive") recorder.stop();
    }
    mediaRecorderRef.current = null;
    audioChunksRef.current = [];
    if (audioLoopRef.current !== null) window.clearInterval(audioLoopRef.current);
    audioLoopRef.current = null;
    mediaStreamRef.current?.getTracks().forEach(track => track.stop());
    mediaStreamRef.current = null;
    if (audioContextRef.current) void audioContextRef.current.close().catch(() => {});
    audioContextRef.current = null;
    analyserRef.current = null;
    sessionRef.current = undefined;
  }, []);

  useEffect(() => () => {
    awakeRef.current = false;
    releaseCapture();
    stopPlayback();
    chatCancelRef.current?.();
    transcriptionRef.current?.abort();
    if (wakeCancelRef.current) {
      wakeCancelRef.current();
      wakeCancelRef.current = null;
    }
  }, [releaseCapture, stopPlayback]);

  useEffect(() => {
    if (!window.jarvisNative) return undefined;
    let active = true;
    void window.jarvisNative.voiceState?.().then(state => {
      if (active) setNativeVoice(previous => previous ?? state);
    }).catch(() => {});
    void window.jarvisNative.consumePendingWake().then((reason) => {
      if (reason && !awakeRef.current) {
        runtimeLog("pending-wake-received", { reason });
        wake();
      }
    });
    const unsubscribe = window.jarvisNative.onNativeCommand((payload) => {
      if (payload.type === 'voice-status' && payload.state) setNativeVoice(payload.state);
      runtimeLog("native-command", { type: payload.type });
      if (payload.type === "voice-input-revoked") {
        releaseCapture();
        sleep();
        setArmed(false);
        setAudioLevel(0);
        setLastHeard("");
      }
      if (payload.type === 'native-wake-word' && !armedRef.current) {
        void arm().then(() => { if (active) wake(); });
      } else if (payload.type === 'native-wake-word' && !awakeRef.current && !speakingRef.current) {
        wake();
      }
      if (payload.type === "system-resume" && !awakeRef.current) {
        updateStatus(armedRef.current ? "armed" : "offline");
        setMode("offline");
      }
      if (payload.type === "hide-dashboard" && !awakeRef.current) {
        updateStatus(armedRef.current ? "armed" : "offline");
      }
      if (payload.type === "show-dashboard" && !awakeRef.current) {
        updateStatus(armedRef.current ? "armed" : "offline");
        setMode("offline");
      }
    });
    return () => { active = false; unsubscribe(); };
  }, [arm, setMode, updateStatus, wake, releaseCapture, sleep]);

  return {
    nativeVoice,
    changingVoice,
    configureVoice,
    arm,
    sleep,
    armed,
    awake,
    status,
    supported,
    lastHeard,
    audioLevel,
    playbackLevel,
    error,
    bargeIn,
  };
}
