const assert = require('node:assert/strict');
const test = require('node:test');
const { createScopedEvents } = require('../electron/scoped-events.cjs');

const FIRST = '00000000-0000-4000-8000-000000000001';
const SECOND = '00000000-0000-4000-8000-000000000002';
const TOKEN_A = 'a'.repeat(64);
const TOKEN_B = 'b'.repeat(64);

function fixtures() {
  const requests = [];
  const sockets = [];
  const fetch = async (url, options) => {
    requests.push({ url, options });
    const [id, token] = requests.length === 1 ? [FIRST, TOKEN_A] : [SECOND, TOKEN_B];
    return Response.json({ session_id: id }, { status: 201, headers: { 'X-Jarvis-Session-Token': token } });
  };
  class FakeSocket extends EventTarget {
    constructor(url, options) {
      super();
      this.url = url;
      this.options = options;
      sockets.push(this);
    }
    close() {
      this.closed = true;
      this.dispatchEvent(new Event('close'));
    }
    message(sessionId, extra = {}) {
      const data = JSON.stringify({ id: 'event', timestamp: 'now', subsystem: 'mission', event_type: 'MissionCreated',
        mission_id: FIRST, session_id: sessionId, ...extra });
      this.dispatchEvent(new MessageEvent('message', { data }));
    }
  }
  const broker = createScopedEvents({ origin: 'http://127.0.0.1:18080', token: 'fixture-api', fetch, WebSocket: FakeSocket });
  return { broker, sockets, requests };
}

test('Electron broker keeps tokens in main and isolates two clients', async () => {
  const { broker, sockets, requests } = fixtures();
  assert.equal(await broker.openSession(1), FIRST);
  assert.equal(await broker.openSession(2), SECOND);
  assert.equal(requests[0].options.redirect, 'error');
  assert.equal(broker.credential(2, FIRST), undefined);
  assert.throws(() => broker.poll(1, SECOND), /Session unavailable/);
  assert.throws(() => broker.poll(1, `${FIRST}?token=fixture`), /Session unavailable/);
  assert.deepEqual(broker.poll(1, FIRST), []);
  assert.deepEqual(broker.poll(2, SECOND), []);
  assert.equal(sockets[0].url, `ws://127.0.0.1:18080/api/sessions/${FIRST}/events`);
  assert.deepEqual(sockets[0].options.headers, { Authorization: 'Bearer fixture-api', 'X-Jarvis-Session-Token': TOKEN_A });
  assert.equal(sockets[1].options.headers['X-Jarvis-Session-Token'], TOKEN_B);
  sockets[0].message(SECOND);
  sockets[0].message(FIRST, { secret: TOKEN_A, payload: { secret: TOKEN_A } });
  const [event] = broker.poll(1, FIRST);
  assert.equal(event.session_id, FIRST);
  assert.equal(JSON.stringify(event).includes(TOKEN_A), false);
  assert.deepEqual(broker.poll(2, SECOND), []);
  broker.clear(1);
  assert.equal(sockets[0].closed, true);
  assert.equal(sockets[1].closed, undefined);
  assert.equal(broker.credential(1, FIRST), undefined);
  broker.clear(2);
});

test('Electron broker bounds its queue and reconnects only when polled after backoff', async () => {
  const { broker, sockets } = fixtures();
  await broker.openSession(1);
  broker.poll(1, FIRST, 0);
  for (let i = 0; i < 100; i++) sockets[0].message(FIRST, { id: String(i) });
  const events = broker.poll(1, FIRST, 100);
  assert.equal(events.length, 32);
  assert.equal(events[0].id, '68');
  sockets[0].close();
  broker.poll(1, FIRST, 200);
  assert.equal(sockets.length, 1);
  broker.poll(1, FIRST, 100_000);
  assert.equal(sockets.length, 2);
  broker.stop(1, FIRST);
  assert.equal(sockets[1].closed, true);
  broker.clear(1);
});
