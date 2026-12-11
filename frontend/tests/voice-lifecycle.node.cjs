const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { voiceConsent, wakeEvidence } = require('../electron/voice-lifecycle.cjs');

const reviewed = 'a'.repeat(64);
const changed = 'b'.repeat(64);

function privateDirectory(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-voice-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test('consent survives relaunch only for the verified binding and stops after explicit revocation', t => {
  const directory = privateDirectory(t);
  const first = voiceConsent(directory);
  assert.equal(first.matches(reviewed), false);
  first.enable(reviewed);
  const reopened = voiceConsent(directory);
  assert.equal(reopened.matches(reviewed), true);
  assert.equal(reopened.matches(changed), false);
  assert.equal(reopened.matches(null), false);
  reopened.disable();
  assert.equal(voiceConsent(directory).matches(reviewed), false);
});

test('consent never follows a link or accepts a readable-by-others policy', t => {
  const directory = privateDirectory(t);
  const consent = voiceConsent(directory);
  consent.enable(reviewed);
  const file = path.join(directory, 'voice-consent-v1.json');
  const other = path.join(directory, 'other');
  fs.chmodSync(file, 0o644);
  assert.equal(consent.matches(reviewed), false);
  fs.chmodSync(file, 0o600);
  fs.renameSync(file, other);
  fs.symlinkSync(other, file);
  assert.equal(consent.matches(reviewed), false);
  consent.disable();
  assert.equal(fs.existsSync(other), true);
});

test('wake readiness requires actual audio frames, not just a child PID or a ready message', () => {
  assert.equal(wakeEvidence({ event: 'ready' }), 'ready');
  assert.equal(wakeEvidence({ event: 'heartbeat', engine_running: 'true', frames: '0' }), 'ready');
  assert.equal(wakeEvidence({ event: 'heartbeat', engine_running: 'false', frames: '25' }), 'failed');
  assert.equal(wakeEvidence({ event: 'heartbeat', engine_running: 'true', frames: '25' }), 'listening');
  assert.equal(wakeEvidence({ event: 'audio-error' }), 'failed');
  assert.equal(wakeEvidence({ event: 'wake' }), null);
});
