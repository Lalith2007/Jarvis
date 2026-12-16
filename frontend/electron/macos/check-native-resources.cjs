const fs = require('node:fs');
const path = require('node:path');
const { resolveBackend } = require('../backend-location.cjs');

function verifyNativeResources(resources, voiceFixture = false) {
  const { dir } = resolveBackend({ packaged: true, resources, bundledRuntime: true });
  if (fs.existsSync(path.join(dir, 'desktop_voice_fixture.py')) !== voiceFixture) {
    throw new Error('The desktop voice fixture must be staged only for a declared acceptance bundle.');
  }
  const root = fs.realpathSync(dir);
  const pending = [root];
  while (pending.length) {
    for (const entry of fs.readdirSync(pending.pop(), { withFileTypes: true })) {
      const file = path.join(entry.parentPath, entry.name);
      if (/^(?:\.env(?:\.|$)|\.venv$|__pycache__$|mcp_servers\.json$)/.test(entry.name) ||
          (entry.parentPath === root && ['data', 'vault'].includes(entry.name))) {
        throw new Error(`Do not package development or user state: ${entry.name}`);
      }
      if (entry.isSymbolicLink()) {
        if (path.isAbsolute(fs.readlinkSync(file)) || !fs.realpathSync(file).startsWith(root + path.sep)) {
          throw new Error('The staged native runtime contains a link outside its root.');
        }
      } else if (entry.isDirectory()) {
        pending.push(file);
      } else if (!entry.isFile()) {
        throw new Error('The staged native runtime contains an unsupported file type.');
      }
    }
  }
}

function verifyBackendSource(source, staged) {
  function compare(relative, isDirectory = false) {
    const from = path.join(source, relative);
    const to = path.join(staged, relative);
    const method = isDirectory ? 'isDirectory' : 'isFile';
    if (!fs.lstatSync(from, { throwIfNoEntry: false })?.[method]() ||
        !fs.lstatSync(to, { throwIfNoEntry: false })?.[method]()) {
      throw new Error(`Backend stage missing or invalid: ${relative}`);
    }
    if (!isDirectory) {
      if (!fs.readFileSync(from).equals(fs.readFileSync(to))) throw new Error(`Backend stage differs: ${relative}`);
      return;
    }
    const entries = fs.readdirSync(from, { withFileTypes: true }).filter(entry =>
      !['__pycache__', '.DS_Store'].includes(entry.name));
    const expected = new Set(entries.map(entry => entry.name));
    for (const name of fs.readdirSync(to)) {
      if (!expected.has(name)) throw new Error(`Unexpected staged source: ${path.join(relative, name)}`);
    }
    for (const entry of entries) compare(path.join(relative, entry.name), entry.isDirectory());
  }
  compare('app', true);
  for (const name of ['main.py', 'desktop_backend.py', 'BACKEND_README.md']) compare(name);
}

function verifyHostedFixture(build, appDir, backend) {
  const profile = 'ai.jarvis.sprint19.hosted-test';
  const enabled = build.appId === profile && build.extraMetadata?.jarvisNativeProfile === profile &&
    build.extraMetadata?.jarvisHostedTest === true && build.extraMetadata?.jarvisVoiceFixture !== true;
  const staged = path.join(backend, 'desktop_hosted_fixture.py');
  const info = fs.lstatSync(staged, { throwIfNoEntry: false });
  if (enabled !== Boolean(info) || (build.extraMetadata?.jarvisHostedTest === true && !enabled)) {
    throw new Error('Hosted Test fixture requires the isolated hosted-test package.');
  }
  if (enabled && (!info.isFile() || !fs.readFileSync(staged).equals(
    fs.readFileSync(path.join(appDir, 'tests/fixtures/desktop_hosted_fixture.py'))))) {
    throw new Error('Hosted Test fixture differs from reviewed source.');
  }
}

module.exports = ({ packager }) => {
  const profile = 'ai.jarvis.sprint19.native-acceptance';
  const appDir = packager.info.appDir;
  const build = packager.config;
  const voiceFixture = build.appId === profile && build.extraMetadata?.jarvisNativeProfile === profile &&
    build.extraMetadata?.jarvisVoiceFixture === true;
  const resources = path.join(appDir, 'native-resources');
  verifyNativeResources(resources, voiceFixture);
  const backend = path.join(resources, 'backend');
  verifyBackendSource(path.resolve(appDir, '../backend'), backend);
  verifyHostedFixture(build, appDir, backend);
};
module.exports.verifyNativeResources = verifyNativeResources;
module.exports.verifyBackendSource = verifyBackendSource;
module.exports.verifyHostedFixture = verifyHostedFixture;
