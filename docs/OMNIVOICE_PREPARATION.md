# OmniVoice Preparation

OmniVoice Studio is prepared as a first-class MCP service in JARVIS.

## Configuration
- Defined in `backend/mcp_servers.json`.
- Runs via its own Python backend process (port 3900).
- Configured to supply capabilities `voice:speak` and `voice:listen`.

## Discovery & Health
- Automatically discovered and connected at startup via the MCP config loader in JARVIS.
- Health status is visible in the JARVIS Dashboard via the `/dashboard` endpoint (`mcp_servers` block).
- Graceful disconnect handled automatically via the `lifespan` process manager hooks.
