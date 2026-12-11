const SESSION_HEADER = 'X-Jarvis-Session-Token';
const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const MAX_SESSIONS = 128;
const MAX_EVENTS = 32;
const EVENT_FIELDS = ['id', 'timestamp', 'subsystem', 'event_type', 'mission_id', 'session_id'];

// Main-process only. Each sender owns its credentials and at most one subscription.
function createScopedEvents({ origin, token, fetch = globalThis.fetch, WebSocket = globalThis.WebSocket }) {
  const clients = new Map();
  const authorization = `Bearer ${token}`;

  function stop(owner, sessionId) {
    const client = clients.get(owner);
    const subscription = client?.subscription;
    if (!subscription || (sessionId !== undefined && sessionId !== subscription.id)) return;
    client.subscription = null;
    subscription.socket?.close();
  }

  async function openSession(owner) {
    if (!clients.has(owner)) clients.set(owner, { credentials: new Map(), subscription: null, opening: false });
    const client = clients.get(owner);
    if (client.opening || client.credentials.size >= MAX_SESSIONS) throw new Error('Session limit reached');
    client.opening = true;
    try {
      const response = await fetch(`${origin}/api/sessions`, {
        method: 'POST', headers: { Authorization: authorization }, redirect: 'error', signal: AbortSignal.timeout(5000),
      });
      if (response.status !== 201) throw new Error('Session unavailable');
      const { session_id: id } = await response.json();
      const credential = response.headers.get(SESSION_HEADER);
      if (clients.get(owner) !== client || typeof id !== 'string' || !SESSION_ID.test(id) || !/^[0-9a-f]{64}$/.test(credential ?? '')) {
        throw new Error('Session unavailable');
      }
      client.credentials.set(id, credential);
      return id;
    } catch {
      throw new Error('Session unavailable');
    } finally {
      client.opening = false;
    }
  }

  function connect(client, subscription, credential) {
    const url = new URL(`/api/sessions/${subscription.id}/events`, origin);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(url.href, { headers: { Authorization: authorization, [SESSION_HEADER]: credential } });
    subscription.socket = socket;
    socket.addEventListener('message', ({ data }) => {
      if (client.subscription !== subscription || subscription.socket !== socket || typeof data !== 'string' || data.length > 4096) return;
      try {
        const event = JSON.parse(data);
        if (event.session_id !== subscription.id || event.subsystem !== 'mission' ||
            EVENT_FIELDS.some((key) => typeof event[key] !== 'string' || event[key].length > 128)) return;
        subscription.failures = 0;
        if (subscription.queue.length === MAX_EVENTS) subscription.queue.shift();
        subscription.queue.push(Object.fromEntries(EVENT_FIELDS.map((key) => [key, event[key]])));
      } catch {
        // Malformed or unsolicited frames do not cross the preload boundary.
      }
    });
    socket.addEventListener('close', () => {
      if (client.subscription !== subscription || subscription.socket !== socket) return;
      subscription.socket = null;
      subscription.retryAt = subscription.lastPoll + Math.min(30_000, 1000 * 2 ** subscription.failures);
      subscription.failures = Math.min(subscription.failures + 1, 5);
    }, { once: true });
  }

  function poll(owner, id, now = performance.now()) {
    const client = clients.get(owner);
    const credential = client?.credentials.get(id);
    if (!credential) throw new Error('Session unavailable');
    if (client.subscription?.id !== id) {
      stop(owner);
      client.subscription = { id, queue: [], socket: null, lastPoll: now, retryAt: now, failures: 0 };
    }
    const subscription = client.subscription;
    subscription.lastPoll = now;
    if (!subscription.socket && now >= subscription.retryAt) connect(client, subscription, credential);
    return subscription.queue.splice(0);
  }

  return {
    openSession, poll, stop,
    credential: (owner, id) => clients.get(owner)?.credentials.get(id),
    forget(owner, id) {
      stop(owner, id);
      clients.get(owner)?.credentials.delete(id);
    },
    clear(owner) {
      stop(owner);
      clients.delete(owner);
    },
  };
}

module.exports = { createScopedEvents, SESSION_HEADER };
