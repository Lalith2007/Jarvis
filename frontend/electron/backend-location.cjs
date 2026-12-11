const fs = require('node:fs');
const path = require('node:path');

function isFile(file) {
  return fs.statSync(file, { throwIfNoEntry: false })?.isFile() === true;
}

function resolveBackend({ packaged, resources, sourceDir, configuredDir, bundledRuntime = false }) {
  if (packaged && bundledRuntime) {
    if (configuredDir !== undefined) throw new Error('The bundled runtime does not accept an override');
    const dir = path.join(resources, 'backend');
    const python = path.join(dir, 'python', 'bin', 'python3.11');
    const entries = [python, path.join(dir, 'desktop_backend.py'), path.join(dir, 'main.py')];
    if (!entries.every(isFile)) throw new Error('The bundled backend runtime is not provisioned.');
    const root = fs.realpathSync(resources);
    if ([dir, ...entries].some(file => !fs.realpathSync(file).startsWith(root + path.sep))) {
      throw new Error('The bundled backend resolves outside the app bundle.');
    }
    fs.accessSync(python, fs.constants.X_OK);
    return { dir, python };
  }
  if (packaged && configuredDir !== undefined && !path.isAbsolute(configuredDir)) {
    throw new Error('JARVIS_BACKEND_DIR must be an absolute path');
  }
  const dir = packaged ? configuredDir ?? path.join(resources, 'backend') : path.resolve(sourceDir, '../../backend');
  const python = path.join(dir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  if (!isFile(path.join(dir, 'desktop_backend.py')) || (packaged && !isFile(python))) {
    throw new Error('Desktop backend is not provisioned');
  }
  return { dir, python: isFile(python) ? python : 'python3' };
}

module.exports = { resolveBackend };
