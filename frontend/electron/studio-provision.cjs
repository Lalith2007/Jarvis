// This record comes only from the signed, application-owned Studio supervisor.
function studioEnvironment(line) {
  const prefix = 'JARVIS_STUDIO_READY ';
  if (!line.startsWith(prefix)) return null;
  try {
    const record = JSON.parse(line.slice(prefix.length));
    if (Object.keys(record).length !== 4 || record.JARVIS_MCP_AUTOCONNECT !== '1' ||
        typeof record.JARVIS_MCP_CONFIG !== 'string' || !/^\/private\/tmp\/j2a\.[A-Za-z0-9_]+\/mcp\.json$/.test(record.JARVIS_MCP_CONFIG) ||
        ![record.JARVIS2_MANIFEST_SHA256, record.JARVIS2_MCP_SHA256]
          .every(pin => typeof pin === 'string' && /^[a-f0-9]{64}$/.test(pin))) return null;
    return record;
  } catch {
    return null;
  }
}

function localBackendPolicy(port, state, studioConfig) {
  if (!/^\d{1,5}$/.test(port)) throw new Error('Invalid loopback port.');
  const literal = file => `(literal ${JSON.stringify(file)})`;
  const rules = ['(version 1)', '(allow default)', '(deny network*)',
    '(deny file-write*)', `(allow file-write* (subpath ${JSON.stringify(state)}) (literal "/dev/null"))`,
    `(allow network-bind network-inbound (local ip "localhost:${port}"))`,
    `(allow network-outbound (remote ip "localhost:${port}"))`];
  if (studioConfig) {
    const base = studioConfig.replace(/mcp\.json$/, '');
    rules.push(`(allow network* (local unix-socket ${literal(base + 'studio.sock')}))`,
      `(allow file-write* (subpath ${JSON.stringify(base.slice(0, -1))}))`,
      `(deny file-write* ${['studio.sock', 'mcp.json', 'binding.json', 'data/voices/reference.mp3']
        .map(name => literal(base + name)).join(' ')})`);
  }
  return rules.join('\n');
}

module.exports = { studioEnvironment, localBackendPolicy };
