const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const { verifyHostedFixture } = require('../electron/macos/check-native-resources.cjs');

const frontend = path.join(__dirname, '..');
const profile = 'ai.jarvis.sprint19.hosted-test';
const metadata = { jarvisNativeProfile: profile, jarvisHostedTest: true };

test('hosted fixture requires the exact Test profile, marker and fixture bytes', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-hosted-stage-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const fixture = path.join(root, 'desktop_hosted_fixture.py');
  const product = { appId: 'ai.jarvis' };
  const enabled = { appId: profile, extraMetadata: metadata };
  verifyHostedFixture(product, frontend, root);
  assert.throws(() => verifyHostedFixture(enabled, frontend, root), /isolated hosted-test package/);
  fs.writeFileSync(fixture, 'not the reviewed fixture');
  assert.throws(() => verifyHostedFixture(product, frontend, root), /isolated hosted-test package/);
  assert.throws(() => verifyHostedFixture(enabled, frontend, root), /differs from reviewed source/);
  fs.copyFileSync(path.join(__dirname, 'fixtures', path.basename(fixture)), fixture);
  verifyHostedFixture(enabled, frontend, root);
  assert.throws(() => verifyHostedFixture({ ...enabled, extraMetadata: { ...metadata, jarvisVoiceFixture: true } }, frontend, root), /isolated hosted-test package/);
  assert.throws(() => verifyHostedFixture({ ...product, extraMetadata: metadata }, frontend, root), /isolated hosted-test package/);
});

test('fixture-free approval cannot start a worker; submit and cancel have no dashboard authority', async () => {
  const filename = path.join(frontend, 'electron/hosted-desktop.cjs');
  const module = { exports: {} };
  const handlers = new Map();
  const dashboard = {};
  const electron = { ipcMain: { handle: (channel, action) => handlers.set(channel, action) },
    BrowserWindow: class { constructor() { assert.fail('Product cannot open Test composer'); } } };
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), { module, __dirname: path.dirname(filename),
    require: name => name === 'electron' ? electron : name === './desktop-lifecycle.cjs' ? require('../electron/desktop-lifecycle.cjs') : require(name) });
  const supervisor = module.exports.createHostedDesktop({ testBuild: false, ready: () => true,
    resolveRuntime: () => assert.fail('Product cannot resolve the Test runtime'),
    dashboardSender: sender => assert.equal(sender, dashboard) });
  for (const action of ['status', 'open', 'revoke']) {
    const snapshot = await handlers.get(`jarvis:hosted-${action}`)(dashboard);
    assert.equal(snapshot.active, false);
    assert.equal(snapshot.test, false);
    assert.equal(snapshot.expiresAt, null);
  }
  assert.throws(() => handlers.get('jarvis:hosted-submit')(dashboard, 'Test text'), /Hosted composer required/);
  assert.throws(() => handlers.get('jarvis:hosted-cancel')(dashboard), /Hosted composer required/);
  await assert.rejects(handlers.get('jarvis:hosted-start')(dashboard), /Hosted composer required/);
  assert.equal(supervisor.hasSession(), false);
});
