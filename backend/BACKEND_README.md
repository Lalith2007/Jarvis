# JARVIS Backend

The backend is the core execution engine of the JARVIS AI Operating System.

It provides the APIs, orchestration layer, memory management, and AI model integration that power the rest of the system.

## Responsibilities

* FastAPI server
* Hermes orchestration kernel
* GLM 5.1 integration
* Prompt management
* Conversation memory
* Obsidian vault integration (planned)
* Tool execution framework (planned)
* Voice service integration (planned)

## Directory Structure

```text
backend/
├── app/
│   ├── agents/
│   ├── api/
│   ├── config/
│   ├── core/
│   ├── llm/
│   ├── memory/
│   ├── tools/
│   ├── voice/
│   └── utils/
├── tests/
├── main.py
└── ARCHITECTURE.md
```

## Running the Backend

Use the locked environment and a free loopback port. Port 18080 is the stabilization example; confirm it is unused before starting.

```bash
uv sync --locked --extra dev --python 3.11 --no-python-downloads
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 18080
```

Use `JARVIS_API_TOKEN` in the backend environment and send a bearer token on private HTTP requests. `GET /api/system/health` identifies the service without a token; `GET /api/system/ready` verifies authenticated readiness. See [Sprint 19 stabilization](../docs/SPRINT19_STABILIZATION.md) for isolated fixture settings and release gates. MCP autoconnect and vault chat transcripts are off by default.

## API

The backend exposes REST endpoints for interacting with JARVIS.

Current endpoint:

* `POST /api/chat`

## Architecture

See `ARCHITECTURE.md` for the complete system design and roadmap.

