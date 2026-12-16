const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { spawn } = require('node:child_process');
const { BrowserWindow, ipcMain } = require('electron');
const { stopOwnedChild } = require('./desktop-lifecycle.cjs');

const page = path.join(__dirname, 'hosted-composer.html');
const pageUrl = pathToFileURL(page).href;
const MAX_FRAME = 64 * 1024;
const MINUTES = 1;
const ATTEMPTS = 10;

function testProcess(backend, state) {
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
  return spawn('/usr/bin/sandbox-exec', ['-p', policy, backend.python, '-E', '-s', '-B', '-m', 'app.llm.desktop_hosted'], {
    cwd: backend.dir, stdio: ['pipe', 'pipe', 'ignore'],
    env: { PATH: '/usr/bin:/bin:/usr/sbin', HOME: state, TMPDIR: state, JARVIS_DESKTOP_LOCAL_ONLY: '1',
      JARVIS_DESKTOP_STATE_DIR: state, PYTHONDONTWRITEBYTECODE: '1' },
  });
}

function createHostedDesktop({ testBuild, stateDir, resolveRuntime, dashboardSender, ready, window }) {
  let grant = null;
  let view = null;
  let stopping = Promise.resolve(true);
  let retired = false;
  let message = testBuild ? 'Off. Start an offline Test conversation.' : 'Off. Live qualification and approval required.';

  function status() {
    return { test: testBuild, active: !!grant?.ready, pending: !!grant && !grant.ready,
      remaining: grant?.remaining ?? 0, expiresAt: grant?.expiresAt ?? null, message };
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
      stopping = stopOwnedChild(ended.child, { grace: 6500, term: 1000, kill: 1000 });
      void stopping.then(exited => { if (!exited) retired = true; }, () => { retired = true; });
    }
    if (close && view && !view.isDestroyed()) {
      const previous = view;
      view = null;
      previous.destroy();
    } else {
      publish();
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
    const unavailable = () => { if (grant === current) void stop('Test conversation unavailable.'); };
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
            message = 'Test mode. No provider traffic.';
            publish();
          } else if (current.busy && reply.type === 'chunk' && typeof reply.content === 'string') {
            current.bytes += Buffer.byteLength(reply.content);
            if (current.bytes > 128 * 1024) return unavailable();
            publish({ type: 'chunk', content: reply.content });
          } else if (current.busy && reply.type === 'done' && current.bytes > 0 &&
                     typeof reply.mission === 'string' && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/.test(reply.mission)) {
            clearTimeout(current.turnTimer);
            current.busy = false;
            publish({ type: 'done', mission: reply.mission });
            if (!current.remaining) void stop('Attempt budget exhausted.');
          } else return unavailable();
        } catch { return unavailable(); }
      }
      if (pendingText.length > MAX_FRAME) unavailable();
    });
  }

  ipcMain.handle('jarvis:hosted-status', event => { dashboardSender(event); return status(); });
  ipcMain.handle('jarvis:hosted-revoke', async event => {
    dashboardSender(event);
    await stop('Authorization revoked.', true);
    return status();
  });
  ipcMain.handle('jarvis:hosted-open', async event => {
    dashboardSender(event);
    if (!testBuild || !ready() || retired) return status();
    if (view && !view.isDestroyed()) { view.show(); return status(); }
    try {
      const composer = new BrowserWindow({ parent: window(), width: 560, height: 550, show: false, autoHideMenuBar: true,
        title: 'J.A.R.V.I.S. — Offline Test conversation', webPreferences: { preload: path.join(__dirname, 'hosted-composer.cjs'),
          sandbox: true, contextIsolation: true, nodeIntegration: false, partition: 'jarvis-hosted-composer' } });
      view = composer;
      const contents = composer.webContents;
      contents.session.setPermissionRequestHandler((_contents, _permission, respond) => respond(false));
      contents.session.setPermissionCheckHandler(() => false);
      contents.on('will-frame-navigate', event => event.preventDefault());
      contents.setWindowOpenHandler(() => ({ action: 'deny' }));
      composer.once('closed', () => {
        if (view !== composer) return;
        view = null;
        void stop('Test conversation closed.');
      });
      contents.once('render-process-gone', () => { if (view === composer) void stop('Test window unavailable.', true); });
      await composer.loadFile(page);
      contents.on('did-start-navigation', () => { if (view === composer) void stop('Test window changed.', true); });
      if (view === composer && ready()) {
        message = 'Review the Test limits, then authorize in this window.';
        publish();
        composer.show();
      }
    } catch {
      void stop('Test conversation unavailable.', true);
    }
    return status();
  });
  ipcMain.handle('jarvis:hosted-start', async event => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    if (!testBuild || !ready() || retired || !await stopping || !ownsComposer(event) || grant || !ready()) return false;
    try {
      const child = testProcess(resolveRuntime(), stateDir);
      const duration = MINUTES * 60_000;
      const current = { child, expiresAt: Date.now() + duration, deadline: performance.now() + duration,
        remaining: ATTEMPTS, ready: false, busy: false, bytes: 0, turnTimer: null };
      grant = current;
      current.timer = setTimeout(() => { if (grant === current) void stop('Authorization expired.'); }, duration);
      current.startup = setTimeout(() => {
        if (grant === current && !current.ready) void stop('Test conversation did not start.');
      }, 10_000);
      attach(current);
      message = 'Starting offline Test mode…';
      publish();
      return true;
    } catch {
      void stop('Test conversation unavailable.');
      return false;
    }
  });
  ipcMain.handle('jarvis:hosted-submit', (event, text) => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    const current = grant;
    if (!current?.ready || current.busy || !current.remaining || performance.now() >= current.deadline ||
        typeof text !== 'string' || !text.trim() || text.length > 4096 || Buffer.byteLength(text) > 4096) return false;
    current.busy = true;
    current.bytes = 0;
    current.remaining--;
    current.turnTimer = setTimeout(() => { if (grant === current) void stop('Test reply timed out.'); }, 36_000);
    current.child.stdin.write(`${JSON.stringify({ text })}\n`);
    publish();
    return true;
  });
  ipcMain.handle('jarvis:hosted-cancel', event => {
    if (!ownsComposer(event)) throw new Error('Hosted composer required');
    void stop('Reply interrupted. Authorization ended.');
  });
  return { stop, hasSession: () => !!(grant || view) };
}

module.exports = { createHostedDesktop };
