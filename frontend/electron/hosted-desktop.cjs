const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { spawn } = require('node:child_process');
const { BrowserWindow, WebContentsView, ipcMain } = require('electron');
const { stopOwnedChild } = require('./desktop-lifecycle.cjs');

const page = path.join(__dirname, 'hosted-composer.html');
const pageUrl = pathToFileURL(page).href;
const MAX_FRAME = 64 * 1024;
const ATTEMPTS = 10;

function runtimeProcess(backend, state, channel) {
  const root = fs.realpathSync(path.dirname(state));
  state = path.join(root, path.basename(state));
  for (const folder of [state, path.join(state, 'vault')]) {
    fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
    const info = fs.lstatSync(folder);
    if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o077)) {
      throw new Error('Hosted state must be private');
    }
  }
  const policy = ['(version 1)', '(allow default)', '(deny network*)',
    '(allow network* (local unix-socket (literal "")))', '(allow network* (remote unix-socket (literal "")))',
    '(deny file-write*)', `(allow file-write* (subpath ${JSON.stringify(state)}) (literal "/dev/null"))`].join('\n');
  const args = ['-p', policy, backend.python, '-E', '-s', '-B', '-m', 'app.llm.desktop_hosted'];
  const stdio = ['pipe', 'pipe', 'ignore'];
  if (channel) {
    args.push('3');
    stdio.push(channel);
  }
  return spawn('/usr/bin/sandbox-exec', args, {
    cwd: backend.dir, stdio,
    env: { PATH: '/usr/bin:/bin:/usr/sbin', HOME: state, TMPDIR: state, JARVIS_DESKTOP_LOCAL_ONLY: '1',
      JARVIS_DESKTOP_STATE_DIR: state, PYTHONDONTWRITEBYTECODE: '1' },
  });
}

function createHostedDesktop({ testBuild, launchBroker, localCheck = false, storageCheck = false, stateDir, resolveRuntime, dashboardSender, ready, window }) {
  if (testBuild && launchBroker) throw new Error('Test and provider authority must be separate');
  const available = testBuild || typeof launchBroker === 'function';
  if (storageCheck && (!localCheck || testBuild)) throw new Error('Storage checks must be offline');
  const embedded = available && !testBuild && (!localCheck || storageCheck);
  let grant = null;
  let view = null;
  let stopping = Promise.resolve(true);
  let retired = false;
  let message = testBuild ? 'Off. Start an offline Test conversation.' :
    available && localCheck ? 'NVIDIA access is off. This build can check setup locally.' :
    available ? 'Off. Review NVIDIA access before sending text.' : 'Off. Live qualification and approval required.';

  function status() {
    const canOpen = available && !retired && ready();
    return { test: testBuild, available, localCheck, storageCheck, canOpen, active: !!grant?.ready, pending: !!grant && !grant.ready,
      remaining: grant?.remaining ?? 0, expiresAt: localCheck ? null : grant?.expiresAt ?? null,
      message: available && !canOpen ? 'Conversation unavailable. Check Settings → Diagnostics.' : message };
  }
  function publish(packet = { type: 'status', ...status() }) {
    if (view && !view.isDestroyed()) view.webContents.send('jarvis:hosted-update', packet);
  }
  function stop(reason = 'Authorization revoked.', close = false) {
    message = reason;
    const ended = grant;
    grant = null;
    if (ended) {
      clearTimeout(ended.timer);
      clearTimeout(ended.startup);
      clearTimeout(ended.turnTimer);
      ended.abort?.abort();
      // End provider authority immediately, even if Runtime is blocked on a turn.
      if (ended.broker?.pid && ended.broker.exitCode === null) ended.broker.kill('SIGTERM');
      stopping = Promise.all([
        stopOwnedChild(ended.child, { grace: 6500, term: 1000, kill: 1000 }),
        stopOwnedChild(ended.broker, { grace: 500, term: 500, kill: 1000 }),
      ]).then(results => results.every(Boolean));
      void stopping.then(exited => { if (!exited) retired = true; }, () => { retired = true; });
    }
    if (close && view && !view.isDestroyed()) {
      const previous = view;
      view = null;
      previous.destroy();
    } else {
      publish();
      // AppKit can return focus to the dashboard rather than its child view.
      // Restore the composer only in the foreground, never steal app focus.
      if (embedded && ended?.broker && !ended.child && view && !view.isDestroyed() && window()?.isFocused?.()) {
        view.webContents.focus();
      }
    }
    return stopping;
  }
  function ownsComposer(event) {
    const sender = view?.webContents;
    return sender && !sender.isDestroyed() && event.sender === sender &&
      event.senderFrame === sender.mainFrame && event.senderFrame?.url === pageUrl;
  }
  function attach(current) {
    const child = current.child;
    let pendingText = '';
    const unavailable = () => { if (grant === current) void stop('Conversation unavailable.'); };
    child.once('error', unavailable);
    child.once('exit', unavailable);
    child.stdin.on('error', unavailable);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', data => {
      if (grant !== current) return;
      if (performance.now() >= current.deadline) return void stop('Authorization expired.');
      pendingText += data;
      for (let index; (index = pendingText.indexOf('\n')) >= 0;) {
        if (index > MAX_FRAME || grant !== current) return unavailable();
        const line = pendingText.slice(0, index);
        pendingText = pendingText.slice(index + 1);
        try {
          const reply = JSON.parse(line);
          if (reply.type === 'ready' && !current.ready && Object.keys(reply).length === 1) {
            current.ready = true;
            clearTimeout(current.startup);
            message = testBuild ? 'Test mode. No provider traffic.' : 'NVIDIA access active for this conversation.';
            publish();
          } else if (current.busy && reply.type === 'chunk' && typeof reply.content === 'string') {
            current.bytes += Buffer.byteLength(reply.content);
            if (current.bytes > 128 * 1024) return unavailable();
            publish({ type: 'chunk', content: reply.content });
          } else if (current.busy && reply.type === 'done' && current.bytes > 0 &&
                     typeof reply.mission === 'string' && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/.test(reply.mission)) {
            const completed = { type: 'done', mission: reply.mission };
            if (!testBuild) {
              const { model, prompt_tokens: input, completion_tokens: output, total_tokens: total } = reply.usage;
              if (model !== 'nvidia/nemotron-3.5-bolt-e4b' || !Number.isInteger(input) || input < 1 || input > 4096 ||
                  !Number.isInteger(output) || output < 1 || output > 128 || total !== input + output) return unavailable();
              completed.usage = { model, prompt_tokens: input, completion_tokens: output, total_tokens: total };
            }
            clearTimeout(current.turnTimer);
            current.busy = false;
            publish(completed);
            if (!current.remaining) void stop('Attempt budget exhausted.');
          } else return unavailable();
        } catch { return unavailable(); }
      }
      if (pendingText.length > MAX_FRAME) unavailable();
    });
  }

  async function prepareBroker(current) {
    const unavailable = () => { if (grant === current) void stop('NVIDIA setup cancelled or unavailable.'); };
    try {
      const broker = await launchBroker(current.abort.signal);
      if (grant !== current) {
        broker.on('error', () => {});
        broker.kill();
        if (!await stopOwnedChild(broker)) retired = true;
        return;
      }
      current.broker = broker;
      broker.once('error', unavailable);
      broker.stdin.on('error', unavailable);
      broker.stdout.on('error', unavailable);
      broker.once('exit', code => {
        if (grant !== current) return;
        if (storageCheck && code === 21 && !current.child) void stop('Synthetic marker saved. Reopen the app and run the check again to verify and remove it.');
        else if (storageCheck && code === 22 && !current.child) void stop('Synthetic marker verified and removed. No NVIDIA request sent.');
        else if (code === 20 && !current.child) void stop('Local check passed. NVIDIA access is off. No request sent.');
        else if (!localCheck && code === 23 && !current.child) void stop('Existing key saved in Keychain. No request sent.');
        else if (!localCheck && code === 24 && !current.child) void stop('Bolt qualification passed. Conversation still off.');
        else if (!localCheck && code === 25 && !current.child) void stop('Save the reviewed key before authorizing a request.');
        else if (code === 26 && !current.child) void stop('Native dialog could not take focus. Bring J.A.R.V.I.S. to the front and review again. No request sent.');
        else if (code === 0 && !current.child) void stop('Setup step complete. Conversation still off.');
        else unavailable();
      });
      broker.stdout.on('data', signal => {
        if (grant !== current) return;
        if (localCheck || !ready() || current.child || signal.length !== 1 || signal[0] !== 0x42 ||
            performance.now() >= current.deadline) return unavailable();
        try {
          current.child = runtimeProcess(resolveRuntime(), stateDir, broker.stdin);
          // Runtime owns the endpoint now. Never read or forward provider frames in Electron.
          broker.stdin.destroy();
          attach(current);
          clearTimeout(current.startup);
          current.startup = setTimeout(unavailable, 10000);
        } catch { unavailable(); }
      });
    } catch { unavailable(); }
  }

  ipcMain.handle('jarvis:hosted-status', event => { dashboardSender(event); return status(); });
  ipcMain.handle('jarvis:hosted-revoke', async event => {
    dashboardSender(event);
    await stop('Authorization revoked.', true);
    return status();
  });
  ipcMain.handle('jarvis:hosted-open', async (event, bounds) => {
    dashboardSender(event);
    if (!available || !ready() || retired) return status();
    const host = window();
    const webPreferences = { preload: path.join(__dirname, 'hosted-composer.cjs'),
      sandbox: true, contextIsolation: true, nodeIntegration: false, partition: 'jarvis-hosted-composer' };
    try {
      let rect;
      if (embedded) {
        const [w, h] = host.getContentSize();
        const zoom = host.webContents.getZoomFactor();
        const { x, y, width, height } = bounds ?? {};
        if (!event.senderFrame.url.endsWith('#/chat') || ![x, y, width, height].every(Number.isFinite) ||
            x < 0 || y < 0 || width < 240 || height < 200 || (x + width) * zoom > w + 1 || (y + height) * zoom > h + 1) {
          await stop('Chat area unavailable.', true);
          return status();
        }
        rect = { x: Math.round(x * zoom), y: Math.round(y * zoom),
          width: Math.floor(width * zoom), height: Math.floor(height * zoom) };
      }
      if (view && !view.isDestroyed()) { view.show(rect); return status(); }
      // Keep typed provenance and transcript in an isolated native surface.
      // The dashboard can position or revoke it, never provide text or consent.
      const surface = embedded ? new WebContentsView({ webPreferences }) : null;
      const composer = surface ? {
        webContents: surface.webContents,
        isDestroyed: () => surface.webContents.isDestroyed(),
        show: area => surface.setBounds(area),
        destroy: () => {
          if (!host.isDestroyed()) host.contentView.removeChildView(surface);
          surface.webContents.close();
        },
        loadFile: file => surface.webContents.loadFile(file),
      } : new BrowserWindow({ parent: host, width: 560, height: 550, show: false, autoHideMenuBar: true,
        title: testBuild ? 'J.A.R.V.I.S. — Offline Test conversation' : 'J.A.R.V.I.S. — NVIDIA setup', webPreferences });
      view = composer;
      const contents = composer.webContents;
      contents.session.setPermissionRequestHandler((_contents, _permission, respond) => respond(false));
      contents.session.setPermissionCheckHandler(() => false);
      contents.on('will-frame-navigate', event => event.preventDefault());
      contents.setWindowOpenHandler(() => ({ action: 'deny' }));
      if (surface) {
        surface.setBounds(rect);
        host.contentView.addChildView(surface);
        const refocus = () => {
          if (view === composer && !contents.isDestroyed() && !grant) contents.focus();
        };
        host.on?.('focus', refocus);
        contents.once('destroyed', () => host.off?.('focus', refocus));
      }
      contents.once('destroyed', () => {
        if (view !== composer) return;
        view = null;
        void stop('Conversation closed.');
      });
      contents.once('render-process-gone', () => { if (view === composer) void stop('Conversation window unavailable.', true); });
      await composer.loadFile(page);
      contents.on('did-start-navigation', () => { if (view === composer) void stop('Conversation window changed.', true); });
      if (view === composer && ready()) {
        message = testBuild ? 'Review the Test limits, then authorize in this window.' : 'Authorization off.';
        publish();
        if (surface) contents.focus();
        else composer.show();
      }
    } catch {
      void stop('Conversation unavailable.', true);
    }
    return status();
  });
  ipcMain.handle('jarvis:hosted-start', async event => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    if (!available || !ready() || retired || !await stopping || !ownsComposer(event) || grant || !ready()) return false;
    try {
      const duration = (testBuild ? 1 : 15) * 60_000;
      const current = { child: null, abort: testBuild ? null : new AbortController(),
        expiresAt: Date.now() + duration, deadline: performance.now() + duration,
        remaining: ATTEMPTS, ready: false, busy: false, bytes: 0, turnTimer: null };
      grant = current;
      current.timer = setTimeout(() => { if (grant === current) void stop('Authorization expired.'); }, duration);
      current.startup = setTimeout(() => {
        if (grant === current && !current.ready) void stop('Conversation did not start.');
      }, testBuild ? 10000 : 120000);
      if (testBuild) {
        current.child = runtimeProcess(resolveRuntime(), stateDir);
        attach(current);
      } else void prepareBroker(current);
      message = testBuild ? 'Starting offline Test mode…' : localCheck ? 'Checking locally…' :
        'Waiting for your decision in the native dialog.';
      publish();
      return true;
    } catch {
      void stop('Conversation unavailable.');
      return false;
    }
  });
  ipcMain.handle('jarvis:hosted-submit', (event, text) => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    const current = grant;
    if (!current?.ready || !ready() || current.busy || !current.remaining || performance.now() >= current.deadline ||
        typeof text !== 'string' || !text.trim() || text.length > 4096 || Buffer.byteLength(text) > 4096) return false;
    current.busy = true;
    current.bytes = 0;
    current.remaining--;
    current.turnTimer = setTimeout(() => { if (grant === current) void stop('Reply timed out.'); }, 36_000);
    current.child.stdin.write(`${JSON.stringify({ text })}\n`);
    publish();
    return true;
  });
  ipcMain.handle('jarvis:hosted-cancel', event => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    void stop('Reply interrupted. Authorization ended.');
  });
  return { stop, hasSession: () => !!(grant || view), isEmbedded: () => embedded && !!view };
}

module.exports = { createHostedDesktop };
