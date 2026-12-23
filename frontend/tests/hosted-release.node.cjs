const assert = require('node:assert/strict');
const { generateKeyPairSync, sign, createHash } = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { launchVerifiedBroker, releaseBroker } = require('../electron/hosted-release.cjs');

function release(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-signed-broker-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const folder = path.join(root, 'HostedBroker');
  fs.mkdirSync(folder, { mode: 0o700 });
  const resources = path.join(root, 'Synthetic.app/Contents/Resources');
  fs.mkdirSync(resources, { recursive: true });
  const archive = path.join(resources, 'app.asar');
  fs.writeFileSync(archive, 'synthetic application');
  const broker = path.join(folder, 'JarvisHostedBroker');
  fs.writeFileSync(broker, `#!/usr/bin/python3 -IB
import os, socket, sys
assert not os.environ.get('NVIDIA_API_KEY') and len(sys.argv) == 1
s = socket.socket(fileno=0)
s.settimeout(4)
s.sendall(b'ready')
print('B', end='', flush=True)
assert s.recv(32) == b'hello'
assert not s.recv(32)
`, { mode: 0o700 });
  const { privateKey, publicKey } = generateKeyPairSync('ed25519');
  const digest = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  const signature = sign(null, Buffer.from(`jarvis-broker-v1:${digest(archive)}:${digest(broker)}`), privateKey);
  fs.writeFileSync(`${broker}.sig`, signature, { mode: 0o600 });
  return { folder, broker, resources, archive, publicKey };
}

test('ordinary source has no release trust; unsigned and cross-release workers cannot launch', async t => {
  const { resources, publicKey, archive, folder, broker } = release(t);
  assert.equal(releaseBroker(resources), null);
  const denied = () => assert.rejects(launchVerifiedBroker(resources, publicKey));
  await assert.rejects(launchVerifiedBroker(resources, publicKey, AbortSignal.abort()));
  await assert.rejects(launchVerifiedBroker(resources, generateKeyPairSync('ed25519').publicKey));
  fs.chmodSync(folder, 0o755);
  await denied();
  fs.chmodSync(folder, 0o700);
  fs.appendFileSync(archive, 'other release');
  await denied();
  fs.writeFileSync(archive, 'synthetic application');
  fs.renameSync(broker, `${broker}.old`);
  fs.symlinkSync(`${broker}.old`, broker);
  await denied();
  fs.unlinkSync(broker);
  fs.renameSync(`${broker}.old`, broker);
  fs.appendFileSync(broker, '# changed');
  await denied();
});

test('verified bytes launch privately; Runtime inherits only the unnamed channel and EOF reaps broker',
  { skip: process.platform !== 'darwin', timeout: 10000 }, async t => {
    const { resources, publicKey, folder } = release(t);
    const broker = await launchVerifiedBroker(resources, publicKey);
    t.after(() => { if (broker.exitCode === null) broker.kill(); });
    const closed = once(broker, 'close');
    const [signal] = await once(broker.stdout, 'data');
    assert.equal(signal.toString(), 'B');
    const runtime = spawn('/usr/bin/python3', ['-IB', '-c',
      'import socket; s=socket.socket(fileno=3); s.settimeout(3); assert s.recv(32)==b"ready"; s.sendall(b"hello")'],
    { env: {}, stdio: ['ignore', 'ignore', 'inherit', broker.stdin] });
    broker.stdin.destroy();
    assert.deepEqual(await once(runtime, 'exit'), [0, null]);
    assert.deepEqual(await closed, [0, null]);
    assert.deepEqual(fs.readdirSync(folder).sort(), ['JarvisHostedBroker', 'JarvisHostedBroker.sig']);
  });
