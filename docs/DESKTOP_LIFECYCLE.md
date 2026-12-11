# Desktop Lifecycle

JARVIS operates as a unified Desktop Application. The lifecycle is strictly managed by Electron, ensuring that all backend and auxiliary services start and terminate predictably.

## Core Flow

1. **Launch**: The user opens the JARVIS desktop app (Electron).
2. **Process Spawn**: Electron spawns the backend Python API.
   - Development: Uses `uv run uvicorn main:app`.
   - Production: Uses the precompiled `jarvis-backend` executable.
3. **Health Check**: Electron polls the `http://127.0.0.1:8000/` root endpoint until healthy.
4. **UI Initialization**: The frontend dashboard and wake word listener are initialized only after the backend is confirmed online.
5. **Termination**: When the user triggers `Cmd+Q` (or quits the app), Electron intercepts the `before-quit` event.
   - It sends a `SIGTERM` to the backend process.
   - The backend uses FastAPI's `lifespan` event to disconnect MCP services, flush logs, and cleanly exit.
   - Electron waits for the processes to die and terminates cleanly.

This guarantees no orphaned python processes and a seamless UX.
