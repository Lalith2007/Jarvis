// Stage a paired candidate in a NEW private directory, never install
// or replace a running release. The ephemeral signing key never leaves Node.
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { createHash, generateKeyPairSync, sign } = require('node:crypto');
const asar = require('@electron/asar');
const { verifyBackendSource, verifyHostedFixture } = require('../electron/macos/check-native-resources.cjs');
const frontend = path.resolve(__dirname, '..');
const profile = 'ai.jarvis.sprint19.product-candidate3';
const name = 'J.A.R.V.I.S.app';
const base = path.join(frontend, 'release/product-candidate3/mac-arm64', name);
const run = (command, ...args) => execFileSync(command, args, { encoding: 'utf8' }).trim();
const digest = data => createHash('sha256').update(data).digest('hex');
const strict = app => run('/usr/bin/codesign', '--verify', '--deep', '--strict', app);
const clone = (from, to) => run('/bin/cp', '-Rc', from, to);

function stage(root, storageCheck, accountPin) {
  strict(base);
  const plist = 'Contents/Info.plist';
  if (run('/usr/libexec/PlistBuddy', '-c', 'Print :CFBundleIdentifier', path.join(base, plist)) !== profile)
    throw new Error('Unexpected shell identity');
  fs.mkdirSync(root, { mode: 0o700 });
  const app = path.join(root, name);
  const archive = path.join(app, 'Contents/Resources/app.asar');
  const tree = path.join(root, 'source');
  const source = path.resolve(frontend, '../backend');
  const backend = path.join(app, 'Contents/Resources/backend');
  clone(base, app);
  asar.extractAll(archive, tree);
  const metadata = JSON.parse(fs.readFileSync(path.join(tree, 'package.json')));
  if (metadata.jarvisNativeProfile !== profile || metadata.jarvisHostedTest || metadata.jarvisLegacyFixture ||
      metadata.jarvisVoiceFixture || metadata.main !== 'electron/main.cjs') throw new Error('Unexpected launch profile');
  fs.writeFileSync(path.join(tree, 'package.json'), JSON.stringify({ ...metadata, jarvisLocalCheck: !accountPin, jarvisStorageCheck: storageCheck }));
  for (const dir of ['dist', 'electron', 'backend/app']) {
    const target = dir === 'backend/app' ? path.join(backend, 'app') : path.join(tree, dir);
    if (!fs.lstatSync(target).isDirectory()) throw new Error('Invalid stage');
    fs.rmSync(target, { recursive: true });
  }
  clone(path.join(frontend, 'dist'), path.join(tree, 'dist'));
  fs.mkdirSync(path.join(tree, 'electron'));
  for (const file of fs.readdirSync(path.join(frontend, 'electron'))) {
    if (/\.(cjs|html)$/.test(file)) fs.copyFileSync(path.join(frontend, 'electron', file), path.join(tree, 'electron', file));
  }
  for (const script of ['launch-jarvis2-acceptance.py', 'jarvis2-studio.py']) {
    fs.copyFileSync(path.join(frontend, 'electron/macos', script), path.join(app, 'Contents/Resources/studio-service', script));
  }
  const stageBackend = path.join(root, 'backend');
  fs.mkdirSync(stageBackend);
  for (const file of ['app', 'desktop_backend.py', 'main.py', 'BACKEND_README.md']) {
    const staged = path.join(stageBackend, file);
    fs.cpSync(path.join(source, file), staged, { recursive: true,
      filter: item => !['__pycache__', '.DS_Store'].includes(path.basename(item)) });
    fs.cpSync(staged, path.join(backend, file), { recursive: true });
  }
  verifyBackendSource(source, stageBackend);
  verifyBackendSource(source, backend);
  verifyHostedFixture({ appId: profile, extraMetadata: metadata }, frontend, backend);
  if (fs.readdirSync(backend).some(file => !['app', 'python', 'main.py', 'desktop_backend.py', 'BACKEND_README.md'].includes(file)))
    throw new Error('Unexpected backend resource');
  const { privateKey, publicKey } = generateKeyPairSync('ed25519');
  const pem = publicKey.export({ type: 'spki', format: 'pem' });
  const launcher = path.join(tree, 'electron/hosted-release.cjs');
  const original = fs.readFileSync(launcher, 'utf8');
  if (!original.includes('const RELEASE_KEY = null;')) throw new Error('Unexpected launcher');
  fs.writeFileSync(launcher, original.replace('const RELEASE_KEY = null;', `const RELEASE_KEY = ${JSON.stringify(pem)};`));
  asar.uncache(archive);
  // createPackage may resolve while output writes are still pending. Wait for
  // the packer process to exit before sealing or signing the archive digest.
  run(path.join(frontend, 'node_modules/.bin/asar'), 'pack', tree, archive);
  const header = digest(asar.getRawHeader(archive).headerString);
  run('/usr/libexec/PlistBuddy', '-c', `Set :ElectronAsarIntegrity:Resources/app.asar:hash ${header}`, path.join(app, plist));
  run('/usr/bin/codesign', '-s', '-', '--force', app);
  strict(app);
  const details = require('node:child_process').spawnSync('/usr/bin/codesign', ['-dv', '--verbose=4', app], { encoding: 'utf8' });
  const pin = /^CDHash=([a-f0-9]{40})$/m.exec(details.stderr)?.[1];
  if (details.status || !pin) throw new Error('Missing release pin');
  const folder = path.join(root, 'HostedBroker');
  fs.mkdirSync(folder, { mode: 0o700 });
  const helper = path.join(folder, 'JarvisHostedBroker');
  // No account fingerprint in argv, metadata, temporary headers or compiler diagnostics.
  const sourceFile = path.join(frontend, 'electron/macos/JarvisHostedBroker.m');
  const prefix = accountPin ? `#define REVIEWED_FREE_BOLT_KEY_SHA256 "${accountPin}"\n` : '';
  const built = require('node:child_process').spawnSync('/usr/bin/clang', [
    '-fobjc-arc', '-Wall', '-Werror', '-framework', 'AppKit', '-framework', 'Security',
    ...(storageCheck ? [`-DLOCAL_KEYCHAIN_CHECK="${digest(`nvapi-${pin}`)}"`] : []),
    `-DREVIEWED_CDHASH="${pin}"`, '-x', 'objective-c', '-', '-o', helper,
  ], { input: prefix + fs.readFileSync(sourceFile, 'utf8'), stdio: ['pipe', 'ignore', 'ignore'] });
  if (built.status !== 0) throw new Error('Broker compilation failed');
  fs.chmodSync(helper, 0o500);
  strict(helper);
  const hash = digest(fs.readFileSync(archive));
  const binding = Buffer.from(`jarvis-broker-v1:${hash}:${digest(fs.readFileSync(helper))}`);
  fs.writeFileSync(`${helper}.sig`, sign(null, binding, privateKey), { flag: 'wx', mode: 0o600 });
  verifyBackendSource(source, backend);
  strict(app);
  console.log(accountPin ? 'Account-bound candidate sealed. No requests authorized.' : `Local check only: ${pin} ASAR ${hash}`);
}

const storageCheck = process.argv[3] === '--synthetic-keychain';
const reviewed = process.argv[3] === '--reviewed-account';
if (process.argv.length !== (storageCheck || reviewed ? 4 : 3) || !path.isAbsolute(process.argv[2])) throw new Error('Expected a new absolute stage directory');
let accountPin = null;
if (reviewed) {
  if (!fs.fstatSync(0).isFIFO()) throw new Error('Private fingerprint pipe required');
  const input = fs.readFileSync(0);
  if (input.length !== 64 || !/^[0-9a-f]{64}$/.test(input.toString('latin1'))) throw new Error('Invalid account fingerprint');
  accountPin = input.toString('latin1');
  input.fill(0);
}
stage(process.argv[2], storageCheck, accountPin);
