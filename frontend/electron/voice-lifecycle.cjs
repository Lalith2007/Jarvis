const fs = require('node:fs');
const path = require('node:path');
const { randomBytes } = require('node:crypto');

const digest = /^[a-f0-9]{64}$/;
const policy = 1; // Increment when the scope of capture or use of audio changes.

function voiceConsent(directory) {
  const file = path.join(directory, 'voice-consent-v1.json');
  function checkDirectory() {
    const info = fs.lstatSync(directory);
    if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o077)) {
      throw new Error('Voice settings directory must be owner-private.');
    }
  }

  return {
    matches(binding) {
      if (typeof binding !== 'string' || !digest.test(binding)) return false;
      try {
        checkDirectory();
        const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
        try {
          const info = fs.fstatSync(fd);
          if (!info.isFile() || info.uid !== process.getuid() || (info.mode & 0o077) || info.size > 256) return false;
          const bytes = Buffer.alloc(257);
          const read = fs.readSync(fd, bytes);
          if (read !== info.size) return false;
          const record = JSON.parse(bytes.subarray(0, read).toString('utf8'));
          return record?.policy === policy && record.binding === binding && Object.keys(record).length === 2;
        } finally {
          fs.closeSync(fd);
        }
      } catch {
        return false;
      }
    },
    enable(binding) {
      checkDirectory();
      if (typeof binding !== 'string' || !digest.test(binding)) throw new Error('Verified voice binding required.');
      const temp = `${file}.${randomBytes(12).toString('hex')}`;
      const fd = fs.openSync(temp, 'wx', 0o600);
      try {
        fs.writeFileSync(fd, JSON.stringify({ policy, binding }));
        fs.fsyncSync(fd);
        fs.renameSync(temp, file);
      } finally {
        fs.closeSync(fd);
        fs.rmSync(temp, { force: true });
      }
    },
    disable() {
      checkDirectory();
      try { fs.unlinkSync(file); } catch (error) { if (error.code !== 'ENOENT') throw error; }
    },
  };
}

function wakeEvidence(payload) {
  if (payload.event === 'ready') return 'ready';
  if (payload.event === 'error' || payload.event === 'audio-error') return 'failed';
  if (payload.event !== 'heartbeat') return null;
  if (payload.engine_running !== 'true') return 'failed';
  if (typeof payload.frames !== 'string' || !/^\d{1,8}$/.test(payload.frames)) return null;
  return Number(payload.frames) > 0 ? 'listening' : 'ready';
}

module.exports = { voiceConsent, wakeEvidence };
