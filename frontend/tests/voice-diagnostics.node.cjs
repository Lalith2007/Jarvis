const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { voiceDiagnostics } = require('../electron/voice-diagnostics.cjs');

const frame = record => `JARVIS_VOICE_TRACE ${JSON.stringify(record)}\n`;

test('keeps only correlated, allowlisted metadata from fragmented diagnostic frames', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-voice-trace-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const session = randomUUID();
  const mission = randomUUID();
  const trace = voiceDiagnostics(dir, id => id === session);
  const row = { stage: 'Synthesis', status: 'failed', session_id: session, mission_id: mission, latency_ms: 45_000,
    error_type: 'TimeoutError', transcript: 'private', details: { credential: 'secret' } };
  const wire = frame(row);
  const receive = trace.receive();
  receive(wire.slice(0, 50));
  receive(wire.slice(50) + frame({ ...row, session_id: randomUUID() }) + frame({ ...row, stage: 'arbitrary text' }));
  receive('x'.repeat(2048) + wire);
  trace.record({ stage: 'Native wake', status: 'started', session_id: session, timestamp: 123 });
  const file = path.join(dir, 'voice-trace.jsonl');
  const lines = fs.readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines.length, 2);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.deepEqual(JSON.parse(lines[0]), { timestamp: JSON.parse(lines[0]).timestamp, stage: 'Synthesis', status: 'failed',
    session_id: session, mission_id: mission, latency_ms: 45_000, error_type: 'TimeoutError' });
  assert.equal(JSON.parse(lines[1]).timestamp, 123);
});

test('does not follow a diagnostic file symlink or write to a permissive file', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-voice-trace-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const target = path.join(dir, 'target');
  const file = path.join(dir, 'voice-trace.jsonl');
  fs.writeFileSync(target, 'unchanged');
  fs.symlinkSync(target, file);
  const record = { stage: 'Native wake', status: 'started', session_id: randomUUID() };
  const trace = voiceDiagnostics(dir, () => true);
  trace.record(record);
  assert.equal(fs.readFileSync(target, 'utf8'), 'unchanged');
  fs.unlinkSync(file);
  fs.writeFileSync(file, 'unchanged');
  fs.chmodSync(file, 0o644);
  trace.record(record);
  assert.equal(fs.readFileSync(file, 'utf8'), 'unchanged');
});
