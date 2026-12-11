import { afterEach, expect, it, vi } from "vitest";
import { sendChatMessageStream, triggerWakeGreeting } from "../services/jarvis-api";

afterEach(() => vi.unstubAllGlobals());

it("keeps the server-issued conversation credential out of the request body", async () => {
  const sessionId = "transport-fixture";
  const credential = "fixture-session-credential";
  const fetchResponse = vi.fn<typeof fetch>().mockImplementation(async () => new Response(
    `data: ${JSON.stringify({ type: "done", session_id: sessionId })}\n\n`,
    { headers: { "X-Jarvis-Session-Token": credential } },
  ));
  vi.stubGlobal("fetch", fetchResponse);

  const send = (session?: string) => new Promise<string>((resolve, reject) => {
    sendChatMessageStream("Fixture", {
      onChunk: () => {},
      onDone: resolve,
      onError: reject,
    }, { session_id: session });
  });
  expect(await send()).toBe(sessionId);
  expect(await send(sessionId)).toBe(sessionId);
  const first = fetchResponse.mock.calls[0][1];
  const second = fetchResponse.mock.calls[1][1];
  expect(new Headers(first?.headers).get("X-Jarvis-Session-Token")).toBeNull();
  expect(new Headers(second?.headers).get("X-Jarvis-Session-Token")).toBe(credential);
  expect(second?.body).not.toContain(credential);
});

it("uses only a public session ID in the native renderer", async () => {
  const sessionId = "electron-fixture";
  const openSession = vi.fn().mockResolvedValue(sessionId);
  vi.stubGlobal("jarvisNative", { openSession });
  const fetchResponse = vi.fn<typeof fetch>().mockImplementation(async () => new Response(
    `data: ${JSON.stringify({ type: "done", session_id: sessionId })}\n\n`,
    { headers: { "X-Jarvis-Session-Token": "never-use-this-in-native" } },
  ));
  vi.stubGlobal("fetch", fetchResponse);
  const send = (session?: string) => new Promise<string>((resolve, reject) => {
    sendChatMessageStream("Fixture", { onChunk: () => {}, onDone: resolve, onError: reject }, { session_id: session });
  });
  expect(await send()).toBe(sessionId);
  expect(await send(sessionId)).toBe(sessionId);
  expect(openSession).toHaveBeenCalledTimes(1);
  for (const [, request] of fetchResponse.mock.calls) {
    const headers = new Headers(request?.headers);
    expect(headers.get("X-Jarvis-Session-Token")).toBeNull();
    expect(headers.get("X-Jarvis-Session-Id")).toBe(sessionId);
    expect(JSON.parse(String(request?.body)).session_id).toBe(sessionId);
    expect(request?.redirect).toBe("error");
  }
});

it("reports audio fallback without dropping wake text or changing its session", async () => {
  const sessionId = "approved-wake-fixture";
  const openSession = vi.fn();
  vi.stubGlobal("jarvisNative", { openSession });
  const fetchResponse = vi.fn<typeof fetch>().mockImplementation(async () => new Response(
    [{ type: "chunk", content: "Ready." }, { type: "audio_unavailable" }, { type: "done", session_id: sessionId }]
      .map(event => `data: ${JSON.stringify(event)}\n\n`).join(""),
    { headers: { "Content-Type": "text/event-stream" } },
  ));
  vi.stubGlobal("fetch", fetchResponse);
  const onChunk = vi.fn();
  const onAudioUnavailable = vi.fn();
  const onAudio = vi.fn();
  const result = await new Promise<string>((resolve, reject) => {
    triggerWakeGreeting({ onChunk, onAudioUnavailable, onAudio, onDone: resolve,
      onSkip: () => reject(new Error("Unexpected skip")), onError: reject }, sessionId);
  });
  expect(result).toBe(sessionId);
  expect(onChunk).toHaveBeenCalledWith("Ready.");
  expect(onAudioUnavailable).toHaveBeenCalledOnce();
  expect(onAudio).not.toHaveBeenCalled();
  expect(openSession).not.toHaveBeenCalled();
  expect(new Headers(fetchResponse.mock.calls[0][1]?.headers).get("X-Jarvis-Session-Id")).toBe(sessionId);
});

it('never hands unscoped or stale native wake audio to playback', async () => {
  const sessionId = crypto.randomUUID();
  const mission_id = crypto.randomUUID();
  const frame = { type: 'voice', content: { wav_base64: 'dGVzdA==' }, mission_id, delivery_id: crypto.randomUUID() };
  const onAudio = vi.fn();
  const logRuntime = vi.fn();
  vi.stubGlobal('jarvisNative', { logRuntime });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response([
    { ...frame, session_id: crypto.randomUUID() },
    { ...frame, session_id: sessionId, delivery_id: undefined },
    { ...frame, session_id: sessionId, content: JSON.stringify(frame.content) },
    { ...frame, session_id: sessionId },
    { type: 'done', session_id: sessionId },
  ].map(event => `data: ${JSON.stringify(event)}\n\n`).join(''), { headers: { 'Content-Type': 'text/event-stream' } })));
  await new Promise<string>((resolve, reject) => triggerWakeGreeting({ onChunk: () => {}, onAudio,
    onDone: resolve, onSkip: () => reject(new Error('Unexpected skip')), onError: reject }, sessionId));
  expect(onAudio).toHaveBeenCalledOnce();
  expect(onAudio).toHaveBeenCalledWith(frame.content.wav_base64, expect.any(Function),
    { session_id: sessionId, mission_id, delivery_id: frame.delivery_id });
  expect(logRuntime).toHaveBeenCalledWith(expect.objectContaining({ stage: 'Audio stream', status: 'rejected' }));
});
