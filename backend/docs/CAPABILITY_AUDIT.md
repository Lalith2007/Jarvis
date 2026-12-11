# Capability Audit

This document lists all built-in capabilities registered in the JARVIS system.

| ID | Name | Category | Permissions | Description |
|---|---|---|---|---|
| `athena.route` | Athena Router | LLM | route | Routes the mission. |
| `browser.capture` | Browser Capture | Browser | browser:read | Capture a screenshot or generate a PDF of the current page. |
| `browser.extract` | Browser Extract | Browser | browser:read | Extract text / scrape DOM content from the current page. |
| `browser.interact` | Browser Interact | Browser | browser:interact | Click an element or fill a form field. |
| `browser.navigate` | Browser Navigate | Browser | browser:navigate | Open a URL in a browser session (per-session cookie persistence). |
| `calendar.create` | Calendar Event | System | calendar:write | Create a calendar event as an .ics file (RFC 5545). |
| `computer.clipboard` | Clipboard | System | clipboard:read, clipboard:write | Read or write the system clipboard (macOS). |
| `computer.filesystem` | Filesystem | Filesystem | fs:read, fs:write | Read, write, list, and search files (sandbox-gated). |
| `computer.process` | Processes | System | process:read | List running processes (read-only). |
| `computer.terminal` | Terminal | System | terminal:execute | Execute a command with no shell interpolation, under a timeout. |
| `email.compose` | Email Compose | Network | email:draft | Compose an email as an .eml draft (RFC 5322). Send needs SMTP creds/MCP. |
| `executor.execute` | Mission Executor | Tool | execute:tools | Executes tools and logic. |
| `github.commit` | Git Commit | System | git:write | Stage and commit changes in a repository (local git, no token). |
| `memory.consolidate` | Memory Consolidation | Memory | None | Distills working memories into a long-term summary record. |
| `memory.retrieve` | Memory Retrieval | Memory | None | Searches for context in Jarvis memory. |
| `memory.store` | Memory Storage | Memory | None | Stores a new fact or context into Jarvis memory. |
| `mission.analyze` | Mission Analyzer | System | analyze | Analyzes the mission. |
| `mission.reflect` | Mission Reflector | Reflection | reflect | Evaluates execution. |
| `obsidian.note` | Obsidian Note Writer | Filesystem | write:vault | Creates or updates a linked Obsidian vault note with frontmatter, tags, and wikilinks. |
| `planner.plan` | Mission Planner | Planner | plan:generate | Generates execution plans from goals. |
| `python.execute` | Python Execute | Python | python:execute | Execute Python source in a subprocess under a timeout. |
| `registry.capabilities` | Capability Registry Reader | Tool | read:capabilities | Lists all registered capabilities inside JARVIS. |
| `registry.models` | Model Registry Reader | Tool | read:models | Lists all available AI models registered in JARVIS. |
| `repository.read` | Repository File Reader | Filesystem | read:repository | Reads repository files (README, LICENSE, docs) and returns their content as authoritative grounding data. |
| `research.gather` | Research Gather | Network | research:search | Gathers deduped, citation-tagged sources for a query (grounding for runtime.generate). |
| `runtime.generate` | Runtime Generative Engine | Tool | execute:generation | Executes generative AI models (LLMs). |
| `social.post` | Social Post | Network | social:post | Draft/post/reply/schedule to a social platform via its connector. |
| `vault.search` | Vault Search | Memory | read:vault | Searches and reads the user's Obsidian vault notes as authoritative grounding. |
| `vision.describe` | Vision Describe | Vision | vision:read | Return grounded image facts (dimensions/format/mode). |
| `vision.ocr` | Vision OCR | Vision | vision:read | Extract text from an image (local tesseract). |
