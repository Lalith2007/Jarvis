const { spawn, spawnSync } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const appDisplayName = "J.A.R.V.I.S.";
const { createInterface } = require('node:readline');
const { app, BrowserWindow, Menu, Tray, dialog, globalShortcut, ipcMain, nativeImage, powerMonitor, session, systemPreferences } = require("electron");
const { waitForBackend, stopOwnedChild, ownedChildStatus } = require("./desktop-lifecycle.cjs");
const { studioEnvironment, localBackendPolicy } = require("./studio-provision.cjs");
const { voiceConsent, wakeEvidence } = require('./voice-lifecycle.cjs');
const { voiceDiagnostics } = require('./voice-diagnostics.cjs');
const { createHostedDesktop } = require('./hosted-desktop.cjs');
const { releaseBroker } = require('./hosted-release.cjs');
const metadata = require('../package.json');
const normalPackagedLaunch = app.isPackaged && metadata.jarvisLegacyFixture !== true;
const nativeProfile = metadata.jarvisNativeProfile ?? 'ai.jarvis';
const voiceFixture = normalPackagedLaunch && nativeProfile === 'ai.jarvis.sprint19.native-acceptance' && metadata.jarvisVoiceFixture === true;
if (normalPackagedLaunch) {
  if (!/^ai\.jarvis(?:\.[a-z0-9-]+)*$/.test(nativeProfile)) throw new Error('Unsupported desktop profile.');
  const profile = path.join(app.getPath('appData'), nativeProfile);
  fs.mkdirSync(profile, { recursive: true, mode: 0o700 });
  app.setPath('userData', profile);
}
const isDev = !app.isPackaged && process.env.JARVIS_ELECTRON_DEV === "1";
// Normal GUI startup never binds the legacy dev port or inherits its overrides.
if (normalPackagedLaunch) process.env.JARVIS_BACKEND_PORT = "18080";
const { FrontendConfig } = require("./config.cjs");
const { isJarvisBackend, waitForStudioBinding } = require("./backend-health.cjs");
const { resolveBackend } = require("./backend-location.cjs");
const { createScopedEvents, SESSION_HEADER } = require("./scoped-events.cjs");
const devUrl = process.env.JARVIS_FRONTEND_URL || FrontendConfig.FRONTEND_DEV_DASHBOARD;
const dashboardFile = path.join(__dirname, "..", "dist", "index.html");
const backendToken = (!normalPackagedLaunch && process.env.JARVIS_API_TOKEN?.trim()) || randomBytes(32).toString("hex");
const scopedEvents = createScopedEvents({ origin: FrontendConfig.BACKEND_ORIGIN, token: backendToken });
const trustedDevOrigin = new URL(FrontendConfig.VITE_DEV_SERVER).origin;
const trustedFile = pathToFileURL(dashboardFile).href;

function isDashboardUrl(url) {
  if (typeof url !== "string") return false;
  const source = url.split("#", 1)[0];
  return source === trustedFile || (isDev && source.startsWith(`${trustedDevOrigin}/`));
}

function dashboardSender(event) {
  const page = mainWindow?.webContents;
  if (!page || page.isDestroyed() || event.sender !== page ||
      !event.senderFrame || event.senderFrame !== page.mainFrame || !isDashboardUrl(event.senderFrame.url)) {
    throw new Error("Dashboard required");
  }
  return page.id;
}
const { wakeDiagnostics } = require("./wake-diagnostics.cjs");

const launchedByAgent = process.env.JARVIS_LAUNCH_AGENT === "1";
const startHidden = !normalPackagedLaunch && (process.env.JARVIS_START_HIDDEN === "1" || (launchedByAgent && process.env.JARVIS_START_HIDDEN !== "0"));

let mainWindow = null;
let tray = null;
let endConversationMenuItem = null;
let isQuitting = false;
let shutdownFinished = false;
let backendReady = false;
let startupComplete = false;
let windowLoaded = false;
const startup = new AbortController();
let backendProcess = null;
let hostedDesktop = null;
let studioProcess = null;
let studioReady = false;
let studioBinding = null;
let wakeProcess = null;
let wakeHeartbeat = null;
let wakePending = false;
let voiceSession = null;
let voiceApprovalPending = false;
let voiceConsentRevision = 0;
let voiceConsentTimer = null;
let voicePhase = 'initializing';
let voiceMessage = 'Starting local services.';
const consent = voiceConsent(app.getPath('userData'));

function desktopState() {
  if (isQuitting) return 'Shutting down';
  if (!startupComplete) return 'Initializing systems';
  return backendReady ? 'Online' : 'Unavailable';
}

function voiceSnapshot() {
  return { phase: voicePhase, message: voiceMessage, desktopState: desktopState(), backendReady,
    fixture: voiceFixture, available: backendReady && studioReady,
    enabled: studioBinding !== null && consent.matches(studioBinding) };
}

function reportVoice(phase, message) {
  voicePhase = phase;
  voiceMessage = message;
  logNative('voice-state', { phase, message });
  publishVoice();
}

function publishVoice() {
  const page = mainWindow?.webContents;
  if (page && !page.isDestroyed() && isDashboardUrl(page.getURL())) {
    page.send('jarvis:native-command', { type: 'voice-status', state: voiceSnapshot() });
  }
  const microphone = !isQuitting && voicePhase === 'listening' ? ' · Microphone on' : '';
  tray?.setToolTip(`${appDisplayName} — ${desktopState()}${microphone}${voiceFixture ? ' · Test mode' : ''}`);
}
const nativeLogDir = path.join(os.homedir(), 'Library', 'Logs', normalPackagedLaunch ? nativeProfile : 'JARVIS');
const runtimeLogPath = path.join(nativeLogDir, "runtime.log");
const unpackedDirname = __dirname.includes("app.asar") ? __dirname.replace("app.asar", "app.asar.unpacked") : __dirname;
const wakeSourcePath = path.join(__dirname, "macos", "JarvisWakeListener.swift");
const wakeInfoPlistPath = path.join(__dirname, "macos", "JarvisWakeListener-Info.plist");
const wakeBuildDir = path.join(unpackedDirname, "macos", "bin");
let wakeBinaryPath;
if (app.isPackaged) {
  wakeBinaryPath = path.join(process.execPath, "..", "jarvis-wake-listener");
} else {
  wakeBinaryPath = path.join(wakeBuildDir, "jarvis-wake-listener");
}

function logNative(message, details = undefined) {
  const line = `[${new Date().toISOString()}] ${message}${details ? ` ${JSON.stringify(details)}` : ""}\n`;
  try {
    fs.mkdirSync(nativeLogDir, { recursive: true });
    fs.appendFileSync(runtimeLogPath, line);
  } catch {
    // Logging should never prevent JARVIS from starting.
  }
  if (isDev) process.stdout.write(line);
}

function isBackendOnline() {
  return isJarvisBackend(FrontendConfig.BACKEND_ORIGIN, backendToken);
}

async function prepareStudio(python, env) {
  const provision = path.join(app.getPath('userData'), 'studio-v1');
  if (!fs.existsSync(provision)) {
    reportVoice('disabled', 'Reviewed Jarvis2 provisioning is missing.');
    return {};
  }
  const entry = path.join(process.resourcesPath, 'studio-service', 'launch-jarvis2-acceptance.py');
  reportVoice('initializing', 'Verifying protected Studio, Jarvis2 and MLX Whisper.');
  const child = spawn(python, ['-I', '-S', '-B', entry, '--supervise', provision], { env, stdio: ['pipe', 'pipe', 'ignore'] });
  studioProcess = child;
  child.stdin.on('error', () => logNative('studio-owner-pipe-unavailable'));
  child.on('error', error => logNative('studio-process-error', { code: error.code }));
  child.stdout.resume();
  child.once('exit', (code, signal) => {
    studioProcess = null;
    const wasReady = studioBinding !== null;
    studioReady = false;
    studioBinding = null;
    if (!isQuitting && wasReady) {
      stopLocalVoice();
      reportVoice('failed', code === 75 ?
        'Voice stopped because memory pressure was unsafe or unavailable. Text is still available.' :
        'Protected Studio stopped. Reopen J.A.R.V.I.S. to restart it.');
    }
    logNative('studio-exit', { code, signal });
  });
  let config = null;
  try {
    await waitForBackend(child, () => true, { service: 'Studio', timeout: 120_000, signal: startup.signal,
      readyLine: line => Boolean(config = studioEnvironment(line)) });
    studioReady = true;
    studioBinding = config.JARVIS2_MANIFEST_SHA256;
    let stoppingWake = null;
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
    child.once('exit', () => lines.close());
    lines.on('line', line => {
      if (studioProcess !== child || isQuitting) return;
      if (line === 'JARVIS_STUDIO_RECOVERING') {
        studioReady = false;
        stoppingWake = stopLocalVoice();
        reportVoice('initializing', 'Recovering local speech. Text is still available.');
      } else if (line === 'JARVIS_STUDIO_RECOVERED' && stoppingWake) {
        const stopped = stoppingWake;
        void stopped.then(async exited => {
          if (studioProcess !== child || isQuitting || stoppingWake !== stopped) return;
          const ready = exited && await waitForStudioBinding(FrontendConfig.BACKEND_ORIGIN, backendToken,
            { signal: startup.signal });
          if (studioProcess !== child || isQuitting || stoppingWake !== stopped) return;
          stoppingWake = null;
          studioReady = ready;
          if (ready) resumeLocalVoice();
          else reportVoice('failed', 'Local speech recovery could not be verified. Text is still available.');
        }).catch(() => {
          if (studioProcess === child && !isQuitting) reportVoice('failed', 'Local speech recovery failed.');
        });
      }
    });
    return config;
  } catch (error) {
    await stopOwnedChild(child, { grace: 12_000 });
    startup.signal.throwIfAborted();
    logNative('studio-unavailable', { type: error.name });
    reportVoice('failed', 'Protected Studio did not pass startup verification. Check provisioning, then reopen J.A.R.V.I.S.');
    return {}; // Keep the dashboard and local backend available without voice.
  }
}

let voiceTrace;
let lastVoiceSessionId;

async function ensureBackend() {
  if (isDev && !app.isPackaged && await isBackendOnline()) {
    startup.signal.throwIfAborted();
    backendReady = true;
    return; // Development can attach to an authenticated backend it does not own.
  }
  startup.signal.throwIfAborted();
  const { dir: backendDir, python } = resolveBackend({
    packaged: app.isPackaged, resources: process.resourcesPath, sourceDir: __dirname,
    bundledRuntime: normalPackagedLaunch,
    configuredDir: normalPackagedLaunch ? undefined : process.env.JARVIS_BACKEND_DIR,
  });
  let env = process.env;
  if (normalPackagedLaunch) {
    const state = path.join(app.getPath('userData'), 'runtime-state-v1');
    fs.mkdirSync(state, { recursive: true, mode: 0o700 });
    const stat = fs.lstatSync(state);
    if (!stat.isDirectory() || stat.uid !== process.getuid() || (stat.mode & 0o077)) {
      throw new Error('The local runtime state directory must be owned by this user and private.');
    }
    voiceTrace = voiceDiagnostics(state, id => id === lastVoiceSessionId);
    env = {
      PATH: '/usr/bin:/bin:/usr/sbin:/sbin', HOME: os.homedir(), TMPDIR: state,
      JARVIS_DESKTOP_LOCAL_ONLY: '1', JARVIS_DESKTOP_STATE_DIR: state, PYTHONDONTWRITEBYTECODE: '1',
    };
    Object.assign(env, await prepareStudio(python, env));
  }
  startup.signal.throwIfAborted();
  const backendArgs = ['-m', voiceFixture ? 'desktop_voice_fixture' : 'desktop_backend', '--port', FrontendConfig.BACKEND_PORT];
  const command = normalPackagedLaunch ? '/usr/bin/sandbox-exec' : python;
  if (normalPackagedLaunch) {
    const policy = localBackendPolicy(FrontendConfig.BACKEND_PORT, env.JARVIS_DESKTOP_STATE_DIR, env.JARVIS_MCP_CONFIG);
    backendArgs.unshift('-p', policy, python, '-E', '-s', '-B');
  }
  const child = spawn(command, backendArgs, {
    cwd: backendDir, env: { ...env, JARVIS_API_TOKEN: backendToken }, stdio: "pipe",
  });
  backendProcess = child;
  if (voiceTrace) child.stdout.on('data', voiceTrace.receive());
  child.stdin.on("error", () => logNative("desktop-owner-pipe-unavailable"));
  child.on("error", error => logNative("backend-process-error", { code: error.code }));
  child.stdout.resume();
  child.stderr.on("data", (chunk) => {
    if (!normalPackagedLaunch) logNative("backend-stderr", { message: chunk.toString("utf8").trim() });
  });
  child.once("exit", (code, signal) => {
    backendProcess = null;
    const wasReady = backendReady;
    backendReady = false;
    if (mainWindow && !mainWindow.isDestroyed()) clearDashboardSessions(mainWindow.webContents.id);
    if (wasReady && !isQuitting) {
      stopLocalVoice();
      void stopOwnedChild(studioProcess, { grace: 12_000 });
      reportVoice('failed', 'Local backend stopped. Reopen J.A.R.V.I.S. to restart it.');
    }
    logNative("backend-exit", { code, signal });
  });
  await waitForBackend(child, isBackendOnline, { signal: startup.signal,
    observe: details => logNative('backend-startup', details) });
  if (normalPackagedLaunch && studioReady) {
    reportVoice('initializing', 'Studio is ready. Checking authenticated OmniVoice MCP and Jarvis2 binding.');
    const ready = await waitForStudioBinding(FrontendConfig.BACKEND_ORIGIN, backendToken, { signal: startup.signal });
    studioReady = studioReady && ready;
    if (!studioReady) {
      await stopOwnedChild(studioProcess, { grace: 12_000 });
      reportVoice('failed', 'Jarvis2 MCP binding did not become ready. Reopen J.A.R.V.I.S. to retry.');
    }
  }
  startup.signal.throwIfAborted();
  if (backendProcess !== child) throw new Error('The owned backend stopped during initialization.');
  backendReady = true;
  logNative("backend-healthy");
}

function ensureWakeHelperBuilt() {
  if (process.platform !== "darwin") {
    logNative("wake-helper-skipped", { reason: "not-darwin", platform: process.platform });
    return false;
  }
  if (!normalPackagedLaunch && process.env.JARVIS_DISABLE_NATIVE_WAKE === "1") {
    logNative("wake-helper-skipped", { reason: "disabled-env" });
    return false;
  }
  if (app.isPackaged) {
    if (fs.existsSync(wakeBinaryPath)) return true;
    logNative("wake-helper-build-failed", { reason: "missing-packaged-binary", binary: wakeBinaryPath });
    return false;
  }

  if (!fs.existsSync(wakeSourcePath)) {
    logNative("wake-helper-skipped", { reason: "missing-source", wakeSourcePath });
    return false;
  }

  const sourceStat = fs.statSync(wakeSourcePath);
  const plistStat = fs.existsSync(wakeInfoPlistPath) ? fs.statSync(wakeInfoPlistPath) : sourceStat;
  const binaryFresh = fs.existsSync(wakeBinaryPath)
    && fs.statSync(wakeBinaryPath).mtimeMs >= sourceStat.mtimeMs
    && fs.statSync(wakeBinaryPath).mtimeMs >= plistStat.mtimeMs;
  if (binaryFresh) return true;

  fs.mkdirSync(wakeBuildDir, { recursive: true });
  logNative("wake-helper-building", { source: wakeSourcePath, binary: wakeBinaryPath });
  const args = ["swiftc", wakeSourcePath, "-o", wakeBinaryPath];
  if (fs.existsSync(wakeInfoPlistPath)) {
    args.push("-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist", "-Xlinker", wakeInfoPlistPath);
  }
  const result = spawnSync("xcrun", args, {
    cwd: path.dirname(wakeSourcePath),
    encoding: "utf8",
  });
  if (result.status !== 0) {
    logNative("wake-helper-build-failed", { stdout: result.stdout, stderr: result.stderr });
    return false;
  }
  logNative("wake-helper-built", { binary: wakeBinaryPath });
  return true;
}

function startWakeHelper(prompt) {
  if (wakeProcess || isQuitting || !consent.matches(studioBinding)) return;
  if (!ensureWakeHelperBuilt()) {
    reportVoice('failed', 'The bundled wake listener is unavailable.');
    return;
  }
  reportVoice(prompt ? 'awaiting-permission' : 'initializing',
    prompt ? 'Checking macOS speech and microphone permissions.' : 'Starting on-device wake detection.');
  const child = spawn(wakeBinaryPath, prompt ? ['--watch-owner', '--prompt-permissions'] : ['--watch-owner'], {
    cwd: path.dirname(wakeBinaryPath), stdio: ['pipe', 'pipe', 'ignore'],
  });
  wakeProcess = child;
  const revision = voiceConsentRevision;
  const current = () => wakeProcess === child && voiceConsentRevision === revision && !isQuitting;
  const fail = message => {
    if (!current()) return;
    stopLocalVoice();
    reportVoice('failed', message);
  };
  const deadline = (ms, message) => {
    clearTimeout(wakeHeartbeat);
    wakeHeartbeat = setTimeout(() => fail(message), ms);
  };
  child.stdin.on('error', () => logNative('wake-owner-pipe-unavailable'));
  child.once('error', () => {
    fail('The native wake listener could not start. Retry from the voice controls.');
    if (wakeProcess === child) wakeProcess = null;
  });
  child.once('spawn', () => {
    if (!current()) return;
    logNative('wake-helper-started', { pid: child.pid });
    wakeDiagnostics.updateState({ listener_running: 'Yes' });
  });
  deadline(prompt ? 120_000 : 15_000, 'The wake listener did not confirm audio input. Retry voice.');
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  lines.on('line', line => {
    if (!current() || !line.startsWith('{') || line.length > 1024) return;
    let payload;
    try { payload = JSON.parse(line); } catch { return; }
    if (!payload || typeof payload.event !== 'string') return;
    if (!consent.matches(studioBinding)) {
      disableLocalVoice();
      return;
    }
    const evidence = wakeEvidence(payload);
    if (payload.event === 'permission-required') {
      stopLocalVoice();
      reportVoice('awaiting-permission', 'macOS speech or microphone access is required to listen.');
    } else if (evidence === 'failed') {
      fail(payload.code === 'on-device-unavailable' ? 'On-device speech recognition is unavailable.' :
        'Native wake could not use local audio. Check voice access and retry.');
    } else if (payload.event === 'speech-permission' || payload.event === 'microphone-permission') {
      const speech = payload.event === 'speech-permission';
      const allowed = speech ? payload.status === '3' : payload.granted === 'true';
      wakeDiagnostics.updateState({ [speech ? 'speech_permission' : 'microphone_permission']: allowed ? 'Granted' : 'Not granted' });
      logNative('wake-permission', { kind: speech ? 'speech' : 'microphone', allowed });
    } else if (evidence === 'ready' || evidence === 'listening') {
      const listening = evidence === 'listening';
      wakeDiagnostics.updateState({ wake_model_loaded: 'Yes', audio_engine_running: 'Yes',
        ...(listening ? { last_audio_frame: new Date().toISOString() } : {}) });
      if (voicePhase !== evidence) reportVoice(evidence, listening ? 'Listening on-device for “Hey Jarvis”.' :
        'Wake engine ready; waiting for microphone frames.');
      deadline(12_000, 'Microphone input stopped. Retry voice.');
    } else if (payload.event === 'wake' && voicePhase === 'listening') {
      void wakeDashboard(Date.now() / 1000);
    }
  });
  child.once('exit', (code, signal) => {
    fail('The native wake listener stopped. Retry from the voice controls.');
    if (wakeProcess === child) wakeProcess = null;
    lines.close();
    logNative('wake-helper-exit', { code, signal });
  });
}

function writeVoiceCommand(action, owner, id) {
  const credential = scopedEvents.credential(owner, id);
  if (!credential || !backendProcess?.stdin.writable) return false;
  backendProcess.stdin.write(`${JSON.stringify({ action, session_id: id, credential })}\n`);
  return true;
}

function endVoiceSession() {
  if (voiceConsentTimer !== null) clearTimeout(voiceConsentTimer);
  voiceConsentTimer = null;
  if (voiceSession) {
    voiceTrace?.record({ stage: 'Voice session', status: 'completed', session_id: voiceSession.id });
    writeVoiceCommand('revoke', voiceSession.owner, voiceSession.id);
    const page = mainWindow?.webContents;
    if (page && !page.isDestroyed()) page.send('jarvis:native-command', { type: 'voice-input-revoked' });
    scopedEvents.forget(voiceSession.owner, voiceSession.id);
  }
  voiceSession = null;
  if (endConversationMenuItem) endConversationMenuItem.enabled = false;
}

function stopLocalVoice() {
  voiceConsentRevision += 1;
  endVoiceSession();
  clearTimeout(wakeHeartbeat);
  const stopped = stopOwnedChild(wakeProcess, { grace: 500 });
  wakeDiagnostics.updateState({ listener_running: 'No', audio_engine_running: 'No', wake_model_loaded: 'No' });
  return stopped;
}

function clearDashboardSessions(owner) {
  if (hostedDesktop?.hasSession()) void hostedDesktop.stop('Dashboard session ended.', true);
  if (voiceSession?.owner === owner) endVoiceSession();
  scopedEvents.clear(owner);
}

function disableLocalVoice() {
  stopLocalVoice();
  try {
    consent.disable();
    reportVoice('disabled', 'Microphone off. Automatic wake is disabled.');
  } catch {
    reportVoice('failed', 'Microphone stopped for this run, but settings could not be revoked. Fix permissions before reopening.');
  }
}

function resumeLocalVoice() {
  if (!backendReady || !studioReady || isQuitting) return;
  if (!consent.matches(studioBinding)) {
    reportVoice('awaiting-consent', 'Protected Jarvis2 is ready. Allow automatic local wake to use the microphone.');
  } else if (systemPreferences.getMediaAccessStatus('microphone') === 'granted') {
    startWakeHelper(false);
  } else {
    reportVoice('awaiting-permission', 'Microphone access is off in macOS. Use Set Up Voice to review permissions.');
  }
}

async function approveVoiceInput() {
  if (!backendReady || !studioReady || isQuitting || voiceApprovalPending || wakeProcess) return voiceSnapshot();
  voiceApprovalPending = true;
  const revision = voiceConsentRevision;
  const binding = studioBinding;
  const current = () => voiceConsentRevision === revision && studioBinding === binding && !isQuitting;
  try {
    if (!consent.matches(binding)) {
      const { response } = await dialog.showMessageBox(mainWindow, {
        type: 'question', title: 'Enable automatic local voice?',
        buttons: ['Cancel', 'Allow on this Mac'], defaultId: 0, cancelId: 0,
        message: 'Listen for “Hey Jarvis” whenever this app is open, even when the dashboard is hidden?',
        detail: 'Wake detection and speech processing stay on this Mac. Turn the microphone off anytime from the dashboard or tray. This choice applies on future launches only while the approved voice settings are unchanged.',
      });
      if (response !== 1 || !current()) return voiceSnapshot();
      consent.enable(binding);
    }
    reportVoice('awaiting-permission', 'Checking macOS microphone permission.');
    const access = systemPreferences.getMediaAccessStatus('microphone');
    const allowed = access === 'granted' || (access === 'not-determined' && await systemPreferences.askForMediaAccess('microphone'));
    if (!current()) return voiceSnapshot();
    if (allowed) startWakeHelper(true);
    else reportVoice('awaiting-permission', 'Enable Microphone for J.A.R.V.I.S. in System Settings → Privacy & Security, then retry.');
  } catch {
    if (current()) reportVoice('failed', 'Voice setup could not complete. Check permissions and retry.');
  } finally {
    voiceApprovalPending = false;
  }
  return voiceSnapshot();
}

function createTray() {
  const icon = nativeImage.createFromDataURL(
    "data:image/svg+xml;base64," +
      Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#02070d"/><circle cx="32" cy="32" r="24" fill="none" stroke="#08c8ff" stroke-width="3"/><circle cx="32" cy="32" r="11" fill="none" stroke="#82edff" stroke-width="2"/><circle cx="32" cy="32" r="4" fill="#08c8ff"/></svg>`).toString("base64")
  );
  tray = new Tray(icon);
  tray.setToolTip(appDisplayName);
  const menu = Menu.buildFromTemplate([
    { label: `Show ${appDisplayName}`, click: showDashboard },
    { label: "Hide Dashboard", click: hideDashboard },
    { label: 'Set Up Voice…', click: async () => { showDashboard(); await approveVoiceInput(); } },
    { id: 'end-conversation', label: 'End Voice Conversation', enabled: false, click: endVoiceSession },
    { label: 'Turn Microphone Off', click: disableLocalVoice },
    { type: "separator" },
    { label: `Quit ${appDisplayName}`, click: () => app.quit() },
  ]);
  endConversationMenuItem = menu.getMenuItemById('end-conversation');
  tray.setContextMenu(menu);
  tray.on("click", showDashboard);
}

function showDashboard() {
  if (!mainWindow) return;
  const now = new Date().toISOString();
  console.log(`[WAKE] ${now} showDashboard() invoked`);
  wakeDiagnostics.writeLog("show-dashboard", "success");
  
  logNative("dashboard-show");
  if (mainWindow.isMinimized()) mainWindow.restore();
  if (!mainWindow.isVisible()) mainWindow.show();
  
  console.log(`[WAKE] ${new Date().toISOString()} BrowserWindow.show() invoked`);
  wakeDiagnostics.writeLog("browser-window-show", "success");
  mainWindow.show();
  
  console.log(`[WAKE] ${new Date().toISOString()} BrowserWindow.focus() invoked`);
  wakeDiagnostics.writeLog("browser-window-focus", "success");
  mainWindow.focus();
  app.show();
  
  console.log(`[WAKE] ${new Date().toISOString()} app.focus() invoked`);
  wakeDiagnostics.writeLog("app-focus", "success");
  app.focus({ steal: true });
  
  console.log(`[WAKE] ${new Date().toISOString()} Window focused success`);
  wakeDiagnostics.updateState({ window_activation: new Date().toISOString(), last_activation: now });
  wakeDiagnostics.writeLog("window-focused", "success");
  
  mainWindow.webContents.send("jarvis:native-command", { type: "show-dashboard" });
}

async function wakeDashboard(detectedAt) {
  const page = mainWindow?.webContents;
  if (!page || page.isDestroyed() || !isDashboardUrl(page.getURL()) || isQuitting ||
      !backendReady || !studioReady || !consent.matches(studioBinding) || wakePending || voiceSession) return;
  wakePending = true;
  const revision = voiceConsentRevision;
  const current = () => voiceConsentRevision === revision && !page.isDestroyed() &&
    isDashboardUrl(page.getURL()) && !isQuitting && consent.matches(studioBinding);
  try {
    const id = await scopedEvents.openSession(page.id);
    if (!current()) { scopedEvents.forget(page.id, id); return; }
    voiceSession = { owner: page.id, id };
    lastVoiceSessionId = id;
    voiceTrace?.record({ stage: 'Native wake', status: 'started', session_id: id, timestamp: detectedAt });
    voiceTrace?.record({ stage: 'Voice authorization', status: 'started', session_id: id });
    const expiresAt = performance.now() + 900_000;
    if (!writeVoiceCommand('approve-voice', page.id, id)) throw new Error('Voice owner pipe closed');
    const credential = scopedEvents.credential(page.id, id);
    for (let attempt = 0; attempt < 10; attempt += 1) {
      if (!current() || voiceSession?.id !== id) return;
      const result = await fetch(`${FrontendConfig.BACKEND_ORIGIN}/api/voice/status`, {
        headers: { Authorization: `Bearer ${backendToken}`, [SESSION_HEADER]: credential, 'X-Jarvis-Session-Id': id },
        redirect: 'error', signal: AbortSignal.timeout(1000),
      });
      if (result.ok && (await result.json()).input_approved === true) {
        if (!current() || voiceSession?.id !== id) return;
        voiceConsentTimer = setTimeout(endVoiceSession, Math.max(0, expiresAt - performance.now()));
        if (endConversationMenuItem) endConversationMenuItem.enabled = true;
        voiceTrace?.record({ stage: 'Voice authorization', status: 'success', session_id: id,
          latency_ms: (Date.now() / 1000 - detectedAt) * 1000 });
        showDashboard();
        page.send('jarvis:native-command', { type: 'native-wake-word' });
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error('Voice admission not confirmed');
  } catch {
    if (current()) {
      if (voiceSession) voiceTrace?.record({ stage: 'Voice authorization', status: 'failed', session_id: voiceSession.id });
      stopLocalVoice();
      reportVoice('failed', 'The reviewed Jarvis2 session could not be opened. Retry voice or use text.');
    }
  } finally {
    wakePending = false;
  }
}

function hideDashboard() {
  if (!mainWindow) return;
  logNative("dashboard-hide");
  mainWindow.hide();
  mainWindow.webContents.send("jarvis:native-command", { type: "hide-dashboard" });
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1720,
    height: 980,
    minWidth: 1180,
    minHeight: 760,
    backgroundColor: "#02070d",
    title: appDisplayName,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      additionalArguments: [`--jarvis-backend-origin=${FrontendConfig.BACKEND_ORIGIN}`],
      backgroundThrottling: false,
    },
  });

  mainWindow.on("close", (event) => {
    if (!isQuitting) {
      event.preventDefault();
      hideDashboard();
    }
  });

  mainWindow.once("ready-to-show", () => {
    if (startHidden) {
      logNative("window-ready-hidden");
      mainWindow.hide();
      mainWindow.webContents.send("jarvis:native-command", { type: "background-start" });
      return;
    }
    logNative("window-ready-visible");
    showDashboard();
  });

  mainWindow.on("page-title-updated", event => event.preventDefault());
  const page = mainWindow.webContents;
  const pageId = page.id;
  page.on("will-frame-navigate", (event) => {
    if (!event.isMainFrame || !isDashboardUrl(event.url)) event.preventDefault();
  });
  page.setWindowOpenHandler(() => ({ action: "deny" }));
  page.on("did-start-navigation", (event) => {
    if (event.isMainFrame && !event.isSameDocument) clearDashboardSessions(pageId);
  });
  page.on('did-navigate-in-page', (_event, url, isMainFrame) => {
    if (isMainFrame && !url.endsWith('#/chat') && hostedDesktop?.isEmbedded()) {
      void hostedDesktop.stop('Chat closed.', true);
    }
  });
  page.on("render-process-gone", () => clearDashboardSessions(pageId));
  page.once("destroyed", () => clearDashboardSessions(pageId));

  logNative("BrowserWindow-created");
  mainWindow.webContents.on('did-start-loading', () => logNative("window-did-start-loading"));
  mainWindow.webContents.on('dom-ready', () => logNative("window-dom-ready"));
  mainWindow.webContents.on('did-finish-load', () => logNative("window-did-finish-load"));
  mainWindow.webContents.on('did-fail-load', (e, code, desc) => logNative("window-did-fail-load", { code, desc }));
  mainWindow.webContents.on('render-process-gone', (e, details) => logNative("window-render-process-gone", { reason: details.reason, exitCode: details.exitCode }));
  mainWindow.webContents.on('unresponsive', () => logNative("window-unresponsive"));
  mainWindow.webContents.on('crashed', () => logNative("window-crashed"));
  mainWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    logNative("renderer-console", { level, message, line, sourceId });
  });

  if (isDev) {
    logNative("window-loadURL", { devUrl });
    await mainWindow.loadURL(devUrl);
  } else {
    logNative("window-loadFile", { path: "dist/index.html" });
    await mainWindow.loadFile(dashboardFile, { hash: "dashboard" });
  }
  windowLoaded = true;
}

function wireIpc() {
  if (normalPackagedLaunch && !voiceFixture) {
    hostedDesktop = createHostedDesktop({
      testBuild: nativeProfile === 'ai.jarvis.sprint19.hosted-test' && metadata.jarvisHostedTest === true,
      localCheck: metadata.jarvisLocalCheck === true,
      storageCheck: metadata.jarvisStorageCheck === true,
      launchBroker: nativeProfile === 'ai.jarvis.sprint19.product-candidate3' && !metadata.jarvisHostedTest &&
        !metadata.jarvisVoiceFixture && !metadata.jarvisLegacyFixture ? releaseBroker(process.resourcesPath) : null,
      stateDir: path.join(app.getPath('userData'), 'hosted-state-v1'),
      resolveRuntime: () => resolveBackend({ packaged: true, resources: process.resourcesPath, bundledRuntime: true }),
      dashboardSender, ready: () => backendReady && !isQuitting, window: () => mainWindow,
    });
  }
  ipcMain.handle("jarvis:session-open", (event) => {
    const owner = dashboardSender(event);
    if (!backendReady || isQuitting) throw new Error("Backend unavailable");
    return scopedEvents.openSession(owner);
  });
  ipcMain.handle("jarvis:voice-session", (event) => {
    const owner = dashboardSender(event);
    if (voiceConsentTimer === null || voiceSession?.owner !== owner || !consent.matches(studioBinding)) {
      throw new Error('Local voice input is not approved');
    }
    return voiceSession.id;
  });
  ipcMain.handle('jarvis:voice-state', event => { dashboardSender(event); return voiceSnapshot(); });
  ipcMain.handle('jarvis:voice-enable', event => { dashboardSender(event); return approveVoiceInput(); });
  ipcMain.handle('jarvis:voice-disable', event => { dashboardSender(event); disableLocalVoice(); return voiceSnapshot(); });
  ipcMain.handle('jarvis:voice-end', event => {
    const owner = dashboardSender(event);
    if (voiceSession?.owner === owner) endVoiceSession();
  });
  ipcMain.handle("jarvis:events-poll", (event, sessionId) => scopedEvents.poll(dashboardSender(event), sessionId));
  ipcMain.handle("jarvis:events-stop", (event, sessionId) => scopedEvents.stop(dashboardSender(event), sessionId));
  ipcMain.handle("jarvis:show-dashboard", () => {
    showDashboard();
    return true;
  });
  ipcMain.handle("jarvis:hide-dashboard", () => {
    hideDashboard();
    return true;
  });
  ipcMain.handle('jarvis:consume-pending-wake', event => { dashboardSender(event); return null; });
  ipcMain.on('jarvis:wake-state', (event, awake) => {
    try { dashboardSender(event); } catch { return; }
    logNative('wake-state', { awake: Boolean(awake) });
  });
  ipcMain.on('jarvis:runtime-log', (event, payload) => {
    try { dashboardSender(event); } catch { return; }
    if (payload?.event === 'voice-observation') {
      if (voiceSession?.id && payload.session_id === voiceSession.id) voiceTrace?.record(payload);
    } else if (typeof payload?.event === 'string' && /^[a-z-]{1,48}$/.test(payload.event)) {
      logNative('renderer', { event: payload.event });
    }
  });

  // Push wake diagnostics state when it changes
  wakeDiagnostics.onStateChange = (snapshot) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("jarvis:native-command", {
        type: "wake-diagnostics",
        data: snapshot
      });
    }
  };
  
  ipcMain.handle('jarvis:owned-services', event => {
    dashboardSender(event);
    return [
      { name: 'Backend', ...ownedChildStatus(backendProcess, backendReady, isQuitting) },
      { name: 'Studio supervisor', ...ownedChildStatus(studioProcess, studioReady, isQuitting) },
      { name: 'Wake listener', ...ownedChildStatus(wakeProcess, voicePhase === 'listening', isQuitting) },
    ];
  });
  ipcMain.handle("jarvis:get-wake-diagnostics", () => {
    return wakeDiagnostics.getSnapshot();
  });
}

function configureBackendAuth() {
  const filter = { urls: [`${FrontendConfig.BACKEND_ORIGIN}/api/*`] };
  session.defaultSession.webRequest.onBeforeSendHeaders(filter, (details, done) => {
    const page = mainWindow?.webContents;
    const headers = details.requestHeaders;
    if (page && !page.isDestroyed() && details.webContentsId === page.id && details.method !== "OPTIONS" &&
        isDashboardUrl(page.getURL())) {
      if (!backendReady || isQuitting) return done({ cancel: true });
      if (details.method === "POST" && new URL(details.url).pathname.replace(/\/$/, "") === "/api/sessions") {
        return done({ cancel: true });
      }
      const sessionIdKey = Object.keys(headers).find((key) => key.toLowerCase() === "x-jarvis-session-id");
      const requestedId = sessionIdKey ? headers[sessionIdKey] : undefined;
      const credential = scopedEvents.credential(page.id, requestedId);
      if (requestedId && !credential) return done({ cancel: true });
      for (const key of Object.keys(headers)) {
        if (["authorization", SESSION_HEADER.toLowerCase()].includes(key.toLowerCase())) delete headers[key];
      }
      headers.Authorization = `Bearer ${backendToken}`;
      if (credential) headers[SESSION_HEADER] = credential;
    }
    done({ requestHeaders: headers });
  });
  session.defaultSession.webRequest.onHeadersReceived(filter, (details, done) => {
    const headers = details.responseHeaders ?? {};
    for (const key of Object.keys(headers)) {
      const name = key.toLowerCase();
      if (name === "location" && details.statusCode >= 300 && details.statusCode < 400) return done({ cancel: true });
      if (name === SESSION_HEADER.toLowerCase()) delete headers[key];
    }
    done({ responseHeaders: headers });
  });
}

function configurePermissions() {
  const allowsAudio = (webContents, permission, details) => Boolean(
    voiceConsentTimer !== null && consent.matches(studioBinding) && webContents && webContents === mainWindow?.webContents &&
    permission === "media" && details.isMainFrame && isDashboardUrl(details.requestingUrl));
  session.defaultSession.setPermissionCheckHandler((webContents, permission, _origin, details) =>
    allowsAudio(webContents, permission, details) && details.mediaType === "audio");
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback, details) => {
    callback(allowsAudio(webContents, permission, details) &&
      details.mediaTypes?.length === 1 && details.mediaTypes[0] === "audio");
  });
}


app.on("child-process-gone", (event, details) => {
  console.log("[APP] child-process-gone:", details);
});

app.commandLine.appendSwitch("autoplay-policy", "no-user-gesture-required");
app.setName(appDisplayName);
app.setAboutPanelOptions({ applicationName: appDisplayName });
logNative("main-start", { isDev, launchedByAgent, startHidden });

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    logNative("second-instance");
    showDashboard();
  });
  app.on("activate", showDashboard);
  app.whenReady().then(async () => {
    if (isQuitting) return;
    logNative("app-when-ready");
    configurePermissions();
    configureBackendAuth();
    wireIpc();
    createTray();
    globalShortcut.register("CommandOrControl+Shift+J", showDashboard);
    powerMonitor.on('suspend', () => {
      if (hostedDesktop?.hasSession()) {
        const embedded = hostedDesktop.isEmbedded();
        void hostedDesktop.stop('Conversation ended when this Mac slept.', true);
        if (embedded && mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('jarvis:native-command', { type: 'hosted-view-closed' });
        }
      }
      stopLocalVoice();
      reportVoice('disabled', 'Microphone paused while this Mac sleeps.');
    });
    powerMonitor.on('resume', () => {
      const prior = wakeProcess;
      if (prior) void stopOwnedChild(prior, { grace: 500 }).then(exited => { if (exited) resumeLocalVoice(); });
      else resumeLocalVoice();
    });
    // Do not block the window on service startup or attempt login registration here.
    await Promise.all([createWindow(), ensureBackend()]);
    if (isQuitting || !backendReady) return;
    startupComplete = true;
    publishVoice();
    resumeLocalVoice(); // The renderer refreshes its queries without remounting the dashboard.
  }).catch(async error => {
    if (isQuitting) return;
    startup.abort();
    startupComplete = true;
    backendReady = false;
    reportVoice('failed', `Local startup failed: ${error.message}`);
    await Promise.all([stopOwnedChild(backendProcess), stopOwnedChild(studioProcess, { grace: 12_000 })]);
    if (!isQuitting && !windowLoaded) {
      dialog.showErrorBox(appDisplayName, 'J.A.R.V.I.S. could not start. Reopen to try again.');
    }
  });

  app.on("before-quit", (event) => {
    if (shutdownFinished) return;
    event.preventDefault();
    if (isQuitting) return;
    isQuitting = true;
    publishVoice();
    startup.abort();
    const ownedWake = wakeProcess;
    stopLocalVoice();
    if (mainWindow && !mainWindow.isDestroyed()) {
      clearDashboardSessions(mainWindow.webContents.id);
      mainWindow.destroy(); // Release renderer microphone, playback and active streams.
    }
    void Promise.all([stopOwnedChild(backendProcess), stopOwnedChild(studioProcess, { grace: 12_000 }),
      stopOwnedChild(ownedWake, { grace: 500 }), hostedDesktop?.stop('Application shutting down.', true) ?? true])
      .then(results => logNative("shutdown-completed", { ownedChildrenExited: results.every(Boolean) }))
      .catch(error => logNative("shutdown-error", { type: error.name }))
      .finally(() => { shutdownFinished = true; app.quit(); });
  });
}

app.on("window-all-closed", (event) => {
  event.preventDefault();
});

app.on("will-quit", () => {
  globalShortcut.unregisterAll();
});
