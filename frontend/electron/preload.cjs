console.log(`[TIMELINE] ${Date.now()} preload.cjs start`);
try {
  const { contextBridge, ipcRenderer } = require("electron");
  const originArg = process.argv.find((arg) => arg.startsWith("--jarvis-backend-origin="));

  contextBridge.exposeInMainWorld("jarvisNative", {
    isNative: true,
    platform: process.platform,
    backendOrigin: originArg?.slice("--jarvis-backend-origin=".length),
    openSession: () => ipcRenderer.invoke("jarvis:session-open"),
    voiceSession: () => ipcRenderer.invoke("jarvis:voice-session"),
    voiceState: () => ipcRenderer.invoke('jarvis:voice-state'),
    enableVoice: () => ipcRenderer.invoke('jarvis:voice-enable'),
    disableVoice: () => ipcRenderer.invoke('jarvis:voice-disable'),
    endVoiceSession: () => ipcRenderer.invoke('jarvis:voice-end'),
    pollMissionEvents: (sessionId) => ipcRenderer.invoke("jarvis:events-poll", sessionId),
    stopMissionEvents: (sessionId) => ipcRenderer.invoke("jarvis:events-stop", sessionId),
    showDashboard: () => ipcRenderer.invoke("jarvis:show-dashboard"),
    hideDashboard: () => ipcRenderer.invoke("jarvis:hide-dashboard"),
    getWakeDiagnostics: () => ipcRenderer.invoke("jarvis:get-wake-diagnostics"),
    ownedServices: () => ipcRenderer.invoke('jarvis:owned-services'),
    hostedStatus: () => ipcRenderer.invoke('jarvis:hosted-status'),
    openHosted: (bounds) => ipcRenderer.invoke('jarvis:hosted-open', bounds),
    revokeHosted: () => ipcRenderer.invoke('jarvis:hosted-revoke'),
    consumePendingWake: () => ipcRenderer.invoke("jarvis:consume-pending-wake"),
    setWakeState: (awake) => ipcRenderer.send("jarvis:wake-state", Boolean(awake)),
    logRuntime: (payload) => ipcRenderer.send("jarvis:runtime-log", payload),
    onNativeCommand: (callback) => {
      const listener = (_event, payload) => callback(payload);
      ipcRenderer.on("jarvis:native-command", listener);
      return () => ipcRenderer.removeListener("jarvis:native-command", listener);
    },
  });
  console.log(`[TIMELINE] ${Date.now()} preload.cjs end`);
} catch (error) {
  console.log(`[TIMELINE] ${Date.now()} preload crash:`, error.stack || error);
}
