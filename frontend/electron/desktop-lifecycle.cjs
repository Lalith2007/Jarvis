const { setTimeout: delay } = require('node:timers/promises');

const LISTENING = 'JARVIS_DESKTOP_LISTENING';
const stopped = child => child.exitCode !== null || child.signalCode !== null;

async function waitForBackend(child, probe, { timeout = 30_000, interval = 200, signal,
  readyLine = line => line === LISTENING, service = 'Backend' } = {}) {
  let listening = false;
  let partial = '';
  let dropping = false;
  let failed = false;
  const onData = chunk => {
    for (const segment of chunk.toString('utf8').match(/[^\n]*\n|[^\n]+/g) ?? []) {
      if (!dropping && partial.length + segment.length <= 1024) partial += segment;
      else dropping = true;
      if (!segment.endsWith('\n')) continue;
      if (!dropping && !listening) listening = readyLine(partial.trimEnd());
      partial = '';
      dropping = false;
    }
  };
  const onError = () => { failed = true; };
  child.stdout.on('data', onData);
  child.once('error', onError);
  try {
    const deadline = performance.now() + timeout;
    while (performance.now() < deadline) {
      signal?.throwIfAborted();
      if (failed || stopped(child)) throw new Error(`${service} exited before readiness. Check runtime provisioning and service conflicts.`);
      if (listening && await probe() && !failed && !stopped(child)) {
        signal?.throwIfAborted();
        return;
      }
      await delay(interval, undefined, { signal });
    }
    throw new Error(`${service} did not become ready before the startup deadline.`);
  } finally {
    child.stdout.off('data', onData);
    child.off('error', onError);
  }
}

function waitForExit(child, timeout) {
  if (stopped(child) || !child.pid) return Promise.resolve(true);
  return new Promise(resolve => {
    const finish = exited => {
      clearTimeout(timer);
      child.off('exit', onExit);
      resolve(exited);
    };
    const onExit = () => finish(true);
    const timer = setTimeout(() => finish(false), timeout);
    child.once('exit', onExit);
  });
}

async function stopOwnedChild(child, { grace = 8000, term = 2000, kill = 1000 } = {}) {
  if (!child) return true;
  child.stdin?.end();
  if (await waitForExit(child, grace)) return true;
  child.kill('SIGTERM');
  if (await waitForExit(child, term)) return true;
  child.kill('SIGKILL');
  return waitForExit(child, kill);
}

function ownedChildStatus(child, ready, stopping) {
  if (!child?.pid || stopped(child)) return { state: 'Not running' };
  return { state: stopping ? 'Stopping' : ready ? 'Ready' : 'Running', pid: child.pid };
}

module.exports = { waitForBackend, stopOwnedChild, ownedChildStatus };
