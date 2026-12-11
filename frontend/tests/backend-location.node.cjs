const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { resolveBackend } = require('../electron/backend-location.cjs');

function provision(dir) {
  const python = path.join(dir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  fs.mkdirSync(path.dirname(python), { recursive: true });
  fs.writeFileSync(python, '', { mode: 0o700 });
  fs.writeFileSync(path.join(dir, 'desktop_backend.py'), '');
  return python;
}

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-backend-test-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

test('packaged launch requires a bundled or explicitly provisioned backend, never an ancestor', t => {
  const root = fixture(t);
  const resources = path.join(root, 'app', 'Contents', 'Resources');
  provision(path.join(root, 'backend'));
  const options = { packaged: true, resources, sourceDir: path.join(resources, 'app.asar', 'electron') };
  assert.throws(() => resolveBackend(options), /backend is not provisioned/);
  assert.throws(() => resolveBackend({ ...options, configuredDir: '../backend' }), /absolute path/);
  const dir = path.join(resources, 'backend');
  const python = provision(dir);
  assert.deepEqual(resolveBackend(options), { dir, python });
  assert.throws(() => resolveBackend({ ...options, configuredDir: path.join(root, 'missing') }), /not provisioned/);
});

test('provisioned backend requires its own interpreter, with no system Python fallback', t => {
  const root = fixture(t);
  const dir = path.join(root, 'provisioned');
  const python = provision(dir);
  const options = { packaged: true, resources: path.join(root, 'resources'), configuredDir: dir };
  assert.deepEqual(resolveBackend(options), { dir, python });
  fs.unlinkSync(python);
  assert.throws(() => resolveBackend(options), /backend is not provisioned/);
});

test('normal GUI provisioning requires a bundled interpreter, not a linked dev environment', t => {
  const resources = fixture(t);
  const dir = path.join(resources, 'backend');
  provision(dir);
  fs.writeFileSync(path.join(dir, 'main.py'), '');
  const options = { packaged: true, resources, bundledRuntime: true };
  assert.throws(() => resolveBackend(options), /bundled backend runtime is not provisioned/);
  const python = path.join(dir, 'python/bin/python3.11');
  fs.mkdirSync(path.dirname(python), { recursive: true });
  const external = path.join(fixture(t), 'python3.11');
  fs.writeFileSync(external, '', { mode: 0o700 });
  fs.symlinkSync(external, python);
  assert.throws(() => resolveBackend(options), /outside the app bundle/);
  fs.unlinkSync(python);
  fs.writeFileSync(python, '', { mode: 0o700 });
  assert.deepEqual(resolveBackend(options), { dir, python });
  assert.throws(() => resolveBackend({ ...options, configuredDir: dir }), /does not accept an override/);
});

test('unpackaged launch resolves only the source project backend', t => {
  const root = fixture(t);
  const dir = path.join(root, 'backend');
  const python = provision(dir);
  const options = { packaged: false, sourceDir: path.join(root, 'frontend', 'electron') };
  assert.deepEqual(resolveBackend(options), { dir, python });
  fs.unlinkSync(python);
  assert.deepEqual(resolveBackend(options), { dir, python: 'python3' });
});
