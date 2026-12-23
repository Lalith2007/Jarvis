// Parent authenticates the post-seal broker. Broker independently verifies the
// running parent's CDHash and nested seal before presenting any native prompt.
const fs = process.versions.electron ? require('original-fs') : require('node:fs');
const path = require('node:path');
const { createHash, createPublicKey, verify } = require('node:crypto');
const { spawn } = require('node:child_process');

// Private release packaging supplies a dedicated Ed25519 public key inside the
// sealed ASAR. No profile, environment variable or sibling file can supply it.
const RELEASE_KEY = null;

function releaseBroker(resources) {
  if (!RELEASE_KEY || process.platform !== 'darwin') return null;
  const key = createPublicKey(RELEASE_KEY);
  return signal => launchVerifiedBroker(resources, key, signal);
}

function privateBytes(file, limit) {
  const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
  try {
    const info = fs.fstatSync(fd);
    if (!info.isFile() || info.uid !== process.getuid() || info.nlink !== 1 || info.mode & 0o077 ||
        info.size < 1 || info.size > limit) throw new Error('Invalid broker resource');
    const data = Buffer.alloc(info.size);
    if (fs.readSync(fd, data) !== info.size) throw new Error('Incomplete broker resource');
    return data;
  } finally { fs.closeSync(fd); }
}

async function launchVerifiedBroker(resources, key, signal) {
  signal?.throwIfAborted();
  const folder = path.resolve(resources, '../../../HostedBroker');
  const info = fs.lstatSync(folder);
  if (!info.isDirectory() || info.uid !== process.getuid() || info.mode & 0o077 ||
      key.type !== 'public' || key.asymmetricKeyType !== 'ed25519') throw new Error('Invalid broker release');
  const file = path.join(folder, 'JarvisHostedBroker');
  const signature = privateBytes(`${file}.sig`, 64);
  const executable = privateBytes(file, 4 * 1024 * 1024);
  const archive = createHash('sha256');
  for await (const block of fs.createReadStream(path.join(resources, 'app.asar'), {
    flags: fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW, signal,
  })) archive.update(block);
  const digest = createHash('sha256').update(executable).digest('hex');
  const binding = Buffer.from(`jarvis-broker-v1:${archive.digest('hex')}:${digest}`);
  if (!verify(null, binding, key, signature)) throw new Error('Broker does not match this application');
  signal?.throwIfAborted();

  // Launch the bytes just verified, never reopen the mutable source for execution.
  const stage = fs.mkdtempSync(path.join(folder, '.run-'));
  const program = path.join(stage, 'JarvisHostedBroker');
  const cleanup = () => {
    try { fs.rmSync(program, { force: true }); fs.rmdirSync(stage); } catch { /* Never remove unknown files. */ }
  };
  try {
    fs.writeFileSync(program, executable, { flag: 'wx', mode: 0o500 });
    const broker = spawn(program, [], { cwd: '/', env: { PATH: '/usr/bin:/bin' }, stdio: ['pipe', 'pipe', 'ignore'] });
    broker.once('close', cleanup);
    return broker;
  } catch (error) {
    cleanup();
    throw error;
  }
}

module.exports = { releaseBroker, launchVerifiedBroker };
