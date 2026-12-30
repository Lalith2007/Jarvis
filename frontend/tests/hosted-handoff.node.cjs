const assert = require('node:assert/strict');
const { EventEmitter, once } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const vm = require('node:vm');

function desktop(t, launchBroker, resolveRuntime, localCheck = false, storageCheck = false) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'hosted-handoff-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const handlers = new Map();
  const dashboard = { senderFrame: { url: 'file:///app/index.html#/chat' } };
  const host = { contentView: { addChildView() {}, removeChildView() {} }, isDestroyed: () => false,
    getContentSize: () => [1200, 800], webContents: { getZoomFactor: () => 1 } };
  const frame = {};
  const sender = Object.assign(new EventEmitter(), { mainFrame: frame, isDestroyed: () => false,
    send: (_, packet) => sender.emit('packet', packet), setWindowOpenHandler() {},
    session: { setPermissionRequestHandler() {}, setPermissionCheckHandler() {} } });
  sender.loadFile = page => { frame.url = pathToFileURL(page).href; };
  sender.close = () => sender.emit('destroyed');
  host.isFocused = () => true;
  sender.focus = () => { sender.focused = true; };
  const electron = { WebContentsView: class {
    webContents = sender;
    setBounds(bounds) { sender.bounds = bounds; }
  }, ipcMain: { handle: (channel, action) => handlers.set(channel, action) },
    BrowserWindow: class extends EventEmitter {
      webContents = sender;
      loadFile(page) { frame.url = pathToFileURL(page).href; }
      isDestroyed() { return false; }
      show() {}
      destroy() { this.emit('closed'); }
    } };
  const dir = path.resolve(__dirname, '../electron');
  const module = { exports: {} };
  vm.runInNewContext(fs.readFileSync(path.join(dir, 'hosted-desktop.cjs'), 'utf8'), {
    module, __dirname: dir, process, Buffer, performance, setTimeout, clearTimeout, AbortController,
    require: name => name === 'electron' ? electron : require(name.startsWith('.') ? path.join(dir, name) : name),
  });
  const supervisor = module.exports.createHostedDesktop({ testBuild: false, launchBroker, resolveRuntime, localCheck, storageCheck,
    stateDir: path.join(root, 'state'), ready: () => true, window: () => host,
    dashboardSender: event => assert.equal(event, dashboard) });
  t.after(() => supervisor.stop('cleanup', true));
  const call = (name, event, ...args) => {
    if ((!localCheck || storageCheck) && name === 'open' && !args.length) args.push({ x: 50, y: 150, width: 460, height: 420 });
    return handlers.get(`jarvis:hosted-${name}`)(event, ...args);
  };
  return { call, dashboard, sender, composer: { sender, senderFrame: frame } };
}

test('live input stays inside Chat, with no dashboard submission or off-screen mount', async t => {
  const { call, dashboard, sender } = desktop(t, () => assert.fail('no consent'));
  await call('open', dashboard, { x: 0, y: 0, width: 2000, height: 1000 });
  assert.equal(sender.mainFrame.url, undefined);
  dashboard.senderFrame.url = 'file:///app/index.html#/settings';
  await call('open', dashboard);
  assert.equal(sender.mainFrame.url, undefined);
  dashboard.senderFrame.url = 'file:///app/index.html#/chat';
  await call('open', dashboard);
  assert.equal(sender.bounds.width, 460);
  assert.throws(() => call('submit', dashboard, 'never'), /composer required/);
  let closed = false;
  sender.once('destroyed', () => { closed = true; });
  await call('revoke', dashboard);
  assert.ok(closed);
});

test('saving restores protected focus and permits another review without starting Runtime', async t => {
  let launches = 0;
  const { call, dashboard, sender, composer } = desktop(t, async () => {
    launches++;
    return spawn(process.execPath, ['-e', 'process.exit(23)'], { stdio: ['pipe', 'pipe', 'ignore'] });
  }, () => assert.fail('no Runtime'));
  await call('open', dashboard);
  for (let attempt = 1; attempt <= 2; attempt++) {
    sender.focused = false;
    const done = new Promise(resolve => {
      function check(packet) {
        if (packet.pending) return;
        sender.off('packet', check);
        resolve(packet);
      }
      sender.on('packet', check);
    });
    assert.equal(await call('start', composer), true);
    const result = await done;
    assert.match(result.message, /key saved in Keychain/);
    assert.equal(result.active, false);
    assert.equal(sender.focused, true);
    assert.equal(launches, attempt);
  }
});

test('revoke while verifying the release cancels startup without creating Runtime', async t => {
  let signal;
  const { call, dashboard, composer } = desktop(t, async pending => {
    signal = pending;
    await once(pending, 'abort');
    throw new Error('cancelled');
  }, () => assert.fail('no runtime'));
  assert.equal((await call('open', dashboard)).available, true);
  const start = call('start', composer);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(signal && !signal.aborted);
  assert.equal((await call('revoke', dashboard)).active, false);
  assert.ok(signal.aborted);
  await start;
  assert.equal(call('status', dashboard).pending, false);
});

for (const [name, script, localCheck, storageCheck] of [
  ['marker saved', 'raise SystemExit(21)', true, true],
  ['marker verified and removed', 'raise SystemExit(22)', true, true],
  ['storage check receiving a conversation signal', 'import time; print("B", end="", flush=True); time.sleep(3)', true, true],
  ['local check receiving a conversation signal', 'import time; print("B", end="", flush=True); time.sleep(3)', true],
  ['completed local check', 'raise SystemExit(20)', true],
  ['setup only', 'pass'],
  ['invalid handoff', 'import time; print("BB", flush=True); time.sleep(3)'],
  ['denied native consent', 'raise SystemExit(1)'],
  ['native dialog could not take focus', 'raise SystemExit(26)'],
]) {
  test(`${name} cannot open a conversation`, { timeout: 8000, skip: process.platform !== 'darwin' }, async t => {
    let resolved = false;
    const { call, dashboard, sender, composer } = desktop(t, async () =>
      spawn('/usr/bin/python3', ['-IB', '-c', script], { env: {}, stdio: ['pipe', 'pipe', 'ignore'] }),
    () => { resolved = true; throw new Error('Runtime must not start'); }, localCheck, storageCheck);
    await call('open', dashboard);
    const ended = new Promise(resolve => sender.on('packet', packet => {
      if (!packet.pending) resolve(packet);
    }));
    assert.equal(await call('start', composer), true);
    const status = await ended;
    assert.equal(status.active, false);
    assert.equal(status.remaining, 0);
    if (name.startsWith('marker')) assert.ok(status.message.includes(name));
    if (name.startsWith('native dialog')) assert.match(status.message, /could not take focus.*No request sent/);
    assert.equal(status.message.startsWith('Local check passed'), name === 'completed local check');
    assert.equal(call('submit', composer, 'blocked'), false);
    assert.equal(resolved, false);
  });
}

test('broker handoff keeps dashboard out, spends one attempt, then revokes both workers',
  { timeout: 15000, skip: process.platform !== 'darwin' }, async t => {
    let broker;
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mission-runtime-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    fs.mkdirSync(path.join(dir, 'app/llm'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'app/llm/desktop_hosted.py'), `import json, socket, sys
s = socket.socket(fileno=3)
s.settimeout(4)
assert s.recv(16) == b'private'
print('{"type":"ready"}', flush=True)
assert json.loads(sys.stdin.readline()) == {'text': 'test'}
s.sendall(b'one')
print('{"type":"chunk","content":"ok"}', flush=True)
print('{"type":"done","mission":"00000000-0000-4000-8000-000000000001","usage":{"model":"nvidia/nemotron-3.5-bolt-e4b","prompt_tokens":31,"completion_tokens":4,"total_tokens":35}}', flush=True)
assert not sys.stdin.read()
`);
    const { call, dashboard, sender, composer } = desktop(t, async () => {
      broker = spawn('/usr/bin/python3', ['-IB', '-c', `import socket,sys
s = socket.socket(fileno=0)
s.settimeout(8)
s.sendall(b'private')
print('B', end='', flush=True)
assert s.recv(16) == b'one'
assert not s.recv(16)`], { env: {}, stdio: ['pipe', 'pipe', 'inherit'] });
      return broker;
    }, () => ({ python: '/usr/bin/python3', dir }));
    const packet = condition => new Promise(resolve => {
      function check(update) { if (condition(update)) { sender.off('packet', check); resolve(update); } }
      sender.on('packet', check);
    });
    await call('open', dashboard);
    await assert.rejects(call('start', dashboard), /composer required/);
    const active = packet(update => update.active);
    assert.equal(await call('start', composer), true);
    const status = await active;
    assert.equal(status.remaining, 10);
    assert.ok(status.expiresAt - Date.now() > 840000);
    assert.throws(() => call('submit', dashboard, 'test'), /composer required/);
    const done = packet(update => update.type === 'done');
    assert.ok(call('submit', composer, 'test'));
    assert.equal(call('submit', composer, 'duplicate'), false);
    assert.deepEqual(JSON.parse(JSON.stringify((await done).usage)), {
      model: 'nvidia/nemotron-3.5-bolt-e4b', prompt_tokens: 31, completion_tokens: 4, total_tokens: 35,
    });
    assert.equal(call('status', dashboard).remaining, 9);
    assert.equal((await call('revoke', dashboard)).active, false);
    assert.ok(broker.exitCode !== null || broker.signalCode !== null);
  });
