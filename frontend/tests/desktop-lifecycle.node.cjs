const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { createServer } = require('node:net');
const test = require('node:test');
const { waitForBackend, stopOwnedChild, ownedChildStatus } = require('../electron/desktop-lifecycle.cjs');

function child(t, source) {
  const proc = spawn(process.execPath, ['-e', source], { stdio: ['pipe', 'pipe', 'ignore'] });
  t.after(() => { if (proc.exitCode === null && proc.signalCode === null) proc.kill('SIGKILL'); });
  return proc;
}

const fixture = `process.stdin.resume(); process.stdout.write('JARVIS_DESKTOP_LISTENING\\n');`;

test('no health request until the owned process announces its listener', async t => {
  const proc = child(t, 'process.stdin.resume()');
  let probes = 0;
  await assert.rejects(waitForBackend(proc, () => { probes += 1; return true; }, { timeout: 150 }), /deadline/);
  assert.equal(probes, 0);
});

test('startup reports listener and authentication separately, never accepting a late probe', async t => {
  const proc = child(t, fixture);
  const stages = [];
  await assert.rejects(waitForBackend(proc, async () => {
    await new Promise(resolve => setTimeout(resolve, 550));
    return true;
  }, { timeout: 500, interval: 5, observe: details => stages.push(details) }), /deadline/);
  assert.deepEqual(stages.map(item => item.stage), ['listening', 'timeout']);
  assert.equal(stages[1].probes, 1);
  assert.ok(stages[1].elapsedMs >= 500);
});

test('a fragmented listener announcement is not authenticated readiness', async t => {
  const proc = child(t, `process.stdin.resume(); process.stdout.write('JARVIS_DESKTOP_');
    setTimeout(() => process.stdout.write('LISTENING\\n'), 20);`);
  let probes = 0;
  await waitForBackend(proc, async () => ++probes === 2, { timeout: 2000, interval: 5 });
  assert.equal(probes, 2);
});

test('quit cancels an in-flight startup before any later readiness probe', async t => {
  const proc = child(t, fixture);
  const controller = new AbortController();
  const startup = waitForBackend(proc, () => {
    controller.abort();
    return true;
  }, { signal: controller.signal });
  await assert.rejects(startup, { name: 'AbortError' });
  assert.equal(await stopOwnedChild(proc), true);
});

test('closing the owner pipe lets the child exit before quit completes', async t => {
  const proc = child(t, fixture);
  await waitForBackend(proc, () => true);
  assert.equal(await stopOwnedChild(proc, { grace: 1500 }), true);
  assert.equal(proc.exitCode, 0);
});

test('shutdown escalates only for a tracked child ignoring EOF and SIGTERM', async t => {
  const sibling = child(t, fixture);
  const proc = child(t, `process.on('SIGTERM', () => {}); setInterval(() => {}, 50); ${fixture}`);
  await Promise.all([waitForBackend(proc, () => true), waitForBackend(sibling, () => true)]);
  assert.equal(await stopOwnedChild(proc, { grace: 40, term: 40 }), true);
  assert.equal(proc.signalCode, 'SIGKILL');
  assert.equal(sibling.exitCode, null);
  assert.equal(sibling.signalCode, null);
});

test('owned child inspection reports spawn, readiness, shutdown and exit separately', async t => {
  assert.deepEqual(ownedChildStatus(null, true, false), { state: 'Not running' });
  const proc = child(t, fixture);
  assert.deepEqual(ownedChildStatus(proc, false, false), { state: 'Running', pid: proc.pid });
  await waitForBackend(proc, () => true);
  assert.deepEqual(ownedChildStatus(proc, true, false), { state: 'Ready', pid: proc.pid });
  assert.deepEqual(ownedChildStatus(proc, true, true), { state: 'Stopping', pid: proc.pid });
  assert.equal(await stopOwnedChild(proc), true);
  assert.deepEqual(ownedChildStatus(proc, true, false), { state: 'Not running' });
});

test('a conflicting loopback listener is not treated as the owned backend', async t => {
  const server = createServer();
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => server.close());
  const proc = child(t, `require('node:net').createServer().listen(${server.address().port}, '127.0.0.1', () => { ${fixture} });`);
  await assert.rejects(waitForBackend(proc, () => assert.fail('must not probe the conflicting service')), /exited/);
  assert.equal(server.listening, true);
});
