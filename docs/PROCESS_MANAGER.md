# Process Manager

The Electron `main.cjs` acts as the primary process manager for the JARVIS AI OS.

## Responsibilities

1. **Backend Instantiation**: Spawns the `uvicorn` backend via `uv run` in dev and direct executable in prod.
2. **Health Monitoring**: Polls the backend health endpoint before initializing frontend components.
3. **Signal Propagation**: Ensures `SIGTERM` is propagated to all child processes (backend, wake-helper).
4. **Environment Injection**: Passes required variables (e.g., paths, flags) down to the backend.

No HTTP shutdown endpoints are used. Process isolation and signal traps ensure no zombie processes.
