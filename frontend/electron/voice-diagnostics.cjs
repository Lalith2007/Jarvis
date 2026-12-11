const fs = require('node:fs');
const path = require('node:path');

const prefix = 'JARVIS_VOICE_TRACE ';
const maxLine = 1024;
const maxFile = 256 * 1024;
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const stages = new Set([
  'Native wake', 'Voice authorization', 'Voice session', 'WakeController', 'Hermes',
  'MissionCreated', 'MissionStarted', 'MissionCompleted', 'MissionFailed', 'MissionCancelled',
  'Athena', 'Runtime greeting', 'Greeting Decision', 'Finalized response',
  'CapabilityManager', 'Protected Jarvis2', 'Synthesis', 'Transcription', 'Audio delivery',
  'Audio stream', 'Audio decode', 'Audio playback', 'Playback acknowledgment',
]);
const statuses = new Set(['started', 'success', 'failed', 'cancelled', 'skipped', 'completed',
  'generated', 'rejected', 'unavailable', 'interrupted', 'played', 'offered']);
const errors = new Set(['PermissionError', 'TimeoutError', 'ValueError', 'ExecutionCancelled',
  'MCPError', 'ConnectionError', 'RuntimeError', 'OSError', 'ValidationError', 'StudioRejected',
  'StudioBindingOrLease', 'StudioTimeout', 'StudioInvalidAudio', 'StudioInferenceError',
  'InvalidStateError', 'EncodingError', 'AbortError', 'NotSupportedError']);

function voiceDiagnostics(directory, ownsSession) {
  const file = path.join(directory, 'voice-trace.jsonl');
  function record(event) {
    if (!event || !stages.has(event.stage) || !statuses.has(event.status) ||
        typeof event.session_id !== 'string' || !uuid.test(event.session_id) || !ownsSession(event.session_id)) return;
    const row = { timestamp: Number.isFinite(event.timestamp) ? event.timestamp : Date.now() / 1000,
      stage: event.stage, status: event.status, session_id: event.session_id };
    for (const key of ['mission_id', 'delivery_id']) {
      if (typeof event[key] === 'string' && uuid.test(event[key])) row[key] = event[key];
    }
    if (Number.isFinite(event.latency_ms) && event.latency_ms >= 0 && event.latency_ms <= 900_000) {
      row.latency_ms = Math.round(event.latency_ms);
    }
    if (errors.has(event.error_type)) row.error_type = event.error_type;
    if (Number.isInteger(event.http_status) && event.http_status >= 100 && event.http_status <= 599) {
      row.http_status = event.http_status;
    }
    const line = `${JSON.stringify(row)}\n`;
    let fd;
    try {
      const { O_WRONLY, O_APPEND, O_CREAT, O_NONBLOCK, O_NOFOLLOW } = fs.constants;
      fd = fs.openSync(file, O_WRONLY | O_APPEND | O_CREAT | O_NONBLOCK | O_NOFOLLOW, 0o600);
      const info = fs.fstatSync(fd);
      if (!info.isFile() || info.uid !== process.getuid() || info.nlink !== 1 || (info.mode & 0o777) !== 0o600) return;
      if (info.size + Buffer.byteLength(line) > maxFile) fs.ftruncateSync(fd, 0);
      fs.writeSync(fd, line);
    } catch { /* Diagnostics never block the voice path. */ }
    finally { if (fd !== undefined) fs.closeSync(fd); }
  }
  function receive() {
    let partial = '';
    let dropping = false;
    return chunk => {
      for (const segment of chunk.toString('utf8').match(/[^\n]*\n|[^\n]+/g) ?? []) {
        if (!dropping && partial.length + segment.length <= maxLine) partial += segment;
        else dropping = true;
        if (!segment.endsWith('\n')) continue;
        if (!dropping && partial.startsWith(prefix)) {
          try { record(JSON.parse(partial.slice(prefix.length))); } catch { /* Ignore malformed observations. */ }
        }
        partial = '';
        dropping = false;
      }
    };
  }
  return { record, receive };
}

module.exports = { voiceDiagnostics };
