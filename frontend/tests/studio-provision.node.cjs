const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { studioEnvironment, localBackendPolicy } = require('../electron/studio-provision.cjs');
const { verifyNativeResources, verifyBackendSource } = require('../electron/macos/check-native-resources.cjs');

const prefix = 'JARVIS_STUDIO_READY ';
const record = {
  JARVIS_MCP_AUTOCONNECT: '1', JARVIS_MCP_CONFIG: '/private/tmp/j2a.abc_123/mcp.json',
  JARVIS2_MANIFEST_SHA256: 'a'.repeat(64), JARVIS2_MCP_SHA256: 'b'.repeat(64),
};

test('only an exact sidecar attestation is accepted', () => {
  assert.deepEqual(studioEnvironment(prefix + JSON.stringify(record)), record);
  assert.equal(studioEnvironment(prefix + 'null'), null);
  assert.equal(studioEnvironment(prefix + JSON.stringify({ ...record, NVIDIA_API_KEY: 'untrusted' })), null);
  assert.equal(studioEnvironment(prefix + JSON.stringify({ ...record, JARVIS_MCP_CONFIG: '/tmp/replaced.json' })), null);
});

test('local backend only gets its loopback port and optional private Studio socket', () => {
  const standalone = localBackendPolicy('18080', '/test/state');
  assert.match(standalone, /\(deny network\*\)/);
  assert.match(standalone, /localhost:18080/);
  assert.doesNotMatch(standalone, /unix-socket/);
  const withStudio = localBackendPolicy('18080', '/test/state', record.JARVIS_MCP_CONFIG);
  assert.match(withStudio, /\/private\/tmp\/j2a\.abc_123\/studio\.sock/);
  assert.match(withStudio, /\(deny file-write\*.*binding\.json/);
  assert.throws(() => localBackendPolicy('18080"))'), /loopback port/);
});

test('native package fails closed on missing assets, data and external links', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-native-package-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  assert.throws(() => verifyNativeResources(root), /not provisioned/);
  const dir = path.join(root, 'backend');
  fs.mkdirSync(path.join(dir, 'python/bin'), { recursive: true });
  for (const name of ['main.py', 'desktop_backend.py', 'python/bin/python3.11']) {
    fs.writeFileSync(path.join(dir, name), '', { mode: 0o700 });
  }
  assert.doesNotThrow(() => verifyNativeResources(root));
  assert.throws(() => verifyNativeResources(root, true), /acceptance bundle/);
  const fixture = path.join(dir, 'desktop_voice_fixture.py');
  fs.writeFileSync(fixture, '');
  assert.throws(() => verifyNativeResources(root), /acceptance bundle/);
  assert.doesNotThrow(() => verifyNativeResources(root, true));
  fs.unlinkSync(fixture);
  fs.symlinkSync('/usr/bin/true', path.join(dir, 'python/external'));
  assert.throws(() => verifyNativeResources(root), /link outside/);
  fs.unlinkSync(path.join(dir, 'python/external'));
  fs.writeFileSync(path.join(dir, '.env.local'), 'fixture');
  assert.throws(() => verifyNativeResources(root), /Do not package development or user state/);
});

test('backend staging rejects missing, changed, extra and linked production source files', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-backend-source-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const source = path.join(root, 'source');
  const staged = path.join(root, 'staged');
  for (const dir of [source, staged]) {
    fs.mkdirSync(path.join(dir, 'app/llm'), { recursive: true });
    for (const name of ['main.py', 'desktop_backend.py', 'BACKEND_README.md', 'app/llm/broker.py']) {
      fs.writeFileSync(path.join(dir, name), name);
    }
  }
  fs.mkdirSync(path.join(source, 'app/__pycache__'));
  fs.writeFileSync(path.join(source, 'app/.DS_Store'), 'ignored');
  const verify = () => verifyBackendSource(source, staged);
  verify();
  const broker = path.join(staged, 'app/llm/broker.py');
  fs.unlinkSync(broker);
  assert.throws(verify, /broker\.py/);
  fs.writeFileSync(broker, 'stale copy');
  assert.throws(verify, /broker\.py/);
  fs.unlinkSync(broker);
  fs.symlinkSync(path.join(source, 'app/llm/broker.py'), broker);
  assert.throws(verify, /broker\.py/);
  fs.unlinkSync(broker);
  fs.writeFileSync(broker, 'app/llm/broker.py');
  fs.writeFileSync(path.join(staged, 'app/llm/old.py'), 'obsolete');
  assert.throws(verify, /old\.py/);
});
