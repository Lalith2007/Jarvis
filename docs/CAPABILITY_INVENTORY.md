# Capability Integration Inventory

Based on an audit of `backend/app/capabilities/builtin/` and the system requirements for Sprint 14, here is the status of the capabilities.

## 1. Computer Control
- **Existing**: `ComputerFilesystemCapability`, `ComputerTerminalCapability`, `ComputerProcessCapability`, `ComputerClipboardCapability`
- **Partially Implemented**: None.
- **Missing**: Mouse, Keyboard, Window Management, OCR, Screenshots. (The module docstring notes GUI automation is scaffolded separately using `pyautogui`).
- **Integration Work**: Implement missing GUI automation (Mouse, Keyboard, Window) via `pyautogui` or macOS native APIs (Applescript/osascript), implement screenshot capture, and OCR using existing libraries or Tesseract.

## 2. Browser Intelligence
- **Existing**: `BrowserNavigateCapability`, `BrowserExtractCapability`, `BrowserInteractCapability`, `BrowserCaptureCapability`.
- **Partially Implemented**: These look like they map to Chromium automation, Search, Navigation, Extraction, Screenshots.
- **Missing**: Forms, Authentication, Multi-tab, Screenshot analysis.
- **Integration Work**: Check if `BrowserInteractCapability` handles forms/auth. Implement multi-tab management and connect `BrowserCaptureCapability` output to a vision LLM capability for analysis.

## 3. Voice OS
- **Existing**: `VoiceTranscribeCapability` (STT), `VoiceSpeakCapability` (TTS).
- **Missing**: Wake word activation, Continuous listening, Interrupt naturally, OmniVoice / VibeVoice MCP integration, graceful fallback to local system voice.
- **Integration Work**: Voice listeners are partially in `frontend/electron/main.cjs` (wake word listener binary). We need to ensure the backend properly handles continuous streaming and interruption. The MCP servers for OmniVoice/VibeVoice need to be registered and mapped dynamically.

## 4. Second Brain
- **Existing**: `ObsidianNoteCapability`
- **Missing**: Graph links (though `_build_markdown` takes `links`), Embeddings, Searchable memory bidirectional sync.
- **Integration Work**: Implement the extraction pipeline from Reflection to Obsidian, and a retrieval mechanism from Obsidian into Memory.

## 5. Autonomous Agents & Automation Engine
- **Existing**: `analyzer_cap.py`, `planner_cap.py`, `executor_cap.py`, `reflector_cap.py`, `research_cap.py`, `python_cap.py`
- **Missing**: Long-running background agents, Scheduled missions, File watchers, Triggers (email, calendar, webhook), Retry policies.
- **Integration Work**: Create an EventBus loop for background agents and a cron/scheduler system (e.g. APScheduler or simple asyncio loop) for triggers.

## 6. Social & External Services
- **Existing**: `github_cap.py`, `social_cap.py`
- **Integration Work**: Shift to purely dynamic MCP configuration for Gmail, Calendar, Slack, Discord, Telegram, WhatsApp, Instagram, X, LinkedIn, Notion. We can use the existing `registry_cap.py` and `mcp_servers.json` to load these instead of native implementations.

## 7. Dynamic MCP Ecosystem
- **Existing**: There is `mcp.py` in API and `mcp_servers.json`.
- **Missing**: Automatic reconnects, health monitoring, dynamic Athena planning updates.
- **Integration Work**: Enhance the MCP manager to reconnect automatically and emit events when capabilities are added/removed so Athena can refresh its tool list.
