function hasJarvisIdentity(health) {
  return health?.status === "ok" && health.service === "jarvis-backend" && health.protocol === 1;
}

async function isJarvisBackend(origin, token, fetchHealth = fetch) {
  try {
    const response = await fetchHealth(`${origin}/api/system/health`, {
      signal: AbortSignal.timeout(800),
      redirect: "error",
    });
    if (!response.ok) return false;
    if (!hasJarvisIdentity(await response.json())) return false;
    const readiness = await fetchHealth(`${origin}/api/system/ready`, {
      signal: AbortSignal.timeout(800),
      redirect: "error",
      headers: { Authorization: `Bearer ${token}` },
    });
    return readiness.ok && hasJarvisIdentity(await readiness.json());
  } catch {
    return false;
  }
}

async function waitForStudioBinding(origin, token, { signal, timeout = 15_000 } = {}) {
  const { setTimeout: delay } = require('node:timers/promises');
  const deadline = performance.now() + timeout;
  while (performance.now() < deadline) {
    signal?.throwIfAborted();
    try {
      const response = await fetch(`${origin}/api/system/ready`, {
        headers: { Authorization: `Bearer ${token}` }, redirect: 'error', signal: AbortSignal.timeout(800),
      });
      if (response.ok && (await response.json()).studio_binding_ready === true) return true;
    } catch {
      // Either the backend exited or the authenticated status is temporarily unavailable.
    }
    await delay(200, undefined, { signal });
  }
  return false;
}

module.exports = { isJarvisBackend, waitForStudioBinding };
