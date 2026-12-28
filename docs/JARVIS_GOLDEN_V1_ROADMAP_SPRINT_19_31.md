# J.A.R.V.I.S. — GOLDEN V1 Engineering Roadmap

**Autonomous AI Operating System**

- **Scope:** Sprint 19 through Sprint 31 (inclusive)
- **Roadmap baseline:** 6 December 2026
- **Status:** Sprint 19 open (S0–S2 accepted; S3–S6 open); Sprints 20–31 proposed implementation sequence
- **Targets, not readiness claims:** January 6, 2027 Alpha; April 6, 2027 GOLDEN V1
- **Target:** Apple Silicon macOS, initially MacBook Air M2 with 8 GB unified memory
- **Authority:** Companion roadmap to `docs/JARVIS_MASTER_SPEC.md`

> **GOLDEN J.A.R.V.I.S. is one intelligent operating environment that understands the owner, plans missions, selects the right intelligence and tools, carries out authorized work, remembers useful context, speaks in its own distinctive voice, and remains trustworthy in everyday use.**

Sprint 19-S6 is the acceptance gate for Sprint 19 only. It is not the release of J.A.R.V.I.S. V1. Sprint 31 is the proposed V1 release gate. No sprint number, passing test count, attractive UI, or declared capability is a substitute for working product evidence.

## 1. The GOLDEN J.A.R.V.I.S. we want at the end

J.A.R.V.I.S. is an AI operating layer above macOS, not a replacement kernel, chatbot, thin LLM wrapper, administrative dashboard, or disconnected collection of tools. The owner specifies outcomes; the system figures out how to achieve them. Its underlying providers, models and tools may evolve without changing the identity of J.A.R.V.I.S.

### 1.1 One intelligence, one identity, one voice

- Speak naturally, interrupt naturally, and continue conversations without pressing buttons or repeating the wake phrase for every turn.
- Jarvis2 is the **exclusive production voice**. Never substitute macOS, browser, generic OmniVoice, cloud, or any other voice when it fails. Preserve the finalized response as text instead.
- Recognize the owner and consenting guests through protected local speaker intelligence; default to English transcription with support for natural Indian English and fast speech. Optional multilingual recognition is an explicit setting.
- Address the verified owner as **Sir**, not by his personal name unless requested. Be composed, precise, respectful and context-aware, with initiative and honest uncertainty.
- Recognize when a speaker is unfamiliar; politely introduce yourself and ask their preferred name when appropriate. Do not assume that someone is the owner because they say so. Guest personalization never implies owner authority.
- Natural pauses, pacing, pronunciation and expressive delivery should follow meaning rather than canned scripts. Preserve actual spoken words in the transcript.

#### The exclusive owner invocation (permanent requirement)

| Speaker and utterance | Required behavior |
|---|---|
| Verified owner: `Hey Jarvis` | Dynamically generate a contextual greeting addressing the owner as Sir. |
| Verified owner: `Jarvis, You there` | Respond with the exact text `For you Sir? Always` and speak it using Jarvis2. |
| Guest or unknown: `Hey Jarvis` | Generate an appropriate greeting dynamically; acknowledge unfamiliarity and politely ask their name when unknown. |
| Guest or uncertain identity: `Jarvis, You there` | Never deliver the exclusive owner response; handle the interaction normally within guest policy. |
| Recognized, consenting returning guest | Use their preferred name and authorized guest context. |

The exclusive response is the **only authorized hardcoded dialogue response in production**. It may be deterministically resolved in an identity-gated mission branch without a cloud LLM request. It must still pass through the canonical ownership, policy, finalization, reflection and Delivery boundaries. It works directly from standby. Case, punctuation, and ordinary pauses may be normalized for invocation matching, without rewriting the actual transcript. Quoted mentions, typed imitations, uncertain matches, replay attempts and unrelated phrases must not trigger it. Dynamic greetings must not use a fixed list or randomized canned scripts. Examples such as “May I know your good name?” are illustrative only. Never expose owner-private details to guests. Voice recognition alone is not sufficient authentication for sensitive actions. Absolute spoof-proof recognition is not assumed; uncertain identity must fail closed for the exclusive response.

### 1.2 An intelligent mission operating environment

- Athena understands goals, context, constraints and available capabilities; constructs typed dependency-aware mission graphs; chooses appropriate models and tools; replans when evidence changes.
- Simple questions use a suitably fast eligible model. Complex work can use several specialized models in sequential or parallel branches, independent review, bounded correction and synthesis. More models are not inherently better.
- Live research is grounded in retrieved evidence, citations, files and authoritative sources. Distinguish factual evidence from model suggestions; never claim an action occurred without a receipt.
- Execute authorized macOS, browser, filesystem, terminal, repository, document, communication and productivity tasks. Ask for approval at the appropriate boundary, not for every routine engineering step.
- Maintain persistent, inspectable missions that can run for extended periods, coexist with conversation, pause, resume, cancel, recover safely and notify the owner. No false progress or silent background activity.

### 1.3 A personal second brain

- Scoped working, episodic, semantic and procedural memory, with evidence, provenance, timestamps, confidence and conflict handling.
- Obsidian as the owner-controlled second brain: People, Projects, Meetings, Research, Daily Notes, Architecture, Conversations (opt-in), Ideas, Tasks and Knowledge. Link, tag and deduplicate useful records; never dump every transcript automatically.
- Retrieve relevant project context when asked to continue prior work. Learn preferences from authorized evidence and feedback. Let the owner inspect, correct, export and remove stored information.
- Keep owner and guest context distinct. No implicit access to private files, vaults, speaker embeddings or credentials.

### 1.4 A living, premium command environment

- Preserve the accepted new dashboard and reactor geometry. Deep black/navy, restrained cyan, precision typography, thin instrumentation, calm cinematic motion. Not a conventional CRUD dashboard or flashy gaming HUD.
- Reactor is the visual embodiment of the system. Use a typed state model: initializing, standby, online, listening, processing, thinking, planning, executing, speaking, interrupted, unavailable, shutting_down. Resolve overlapping mission/audio states with explicit precedence and honest status labels.
- Standby breathes gently; online has slow orbital movement; listening reacts to real microphone activity; thinking rotates layered rings; planning has structured sweeps; executing shows meaningful activity; speaking pumps to actual playback energy; interrupted briefly breaks motion; unavailable dims; shutdown powers down gracefully. No fabricated waveform, fake telemetry or canned progress.
- Keep microphone on/off visible. No End Voice Conversation button in the main dashboard/chat; secondary tray action remains accessible. Natural dismissal and configurable inactivity return to wake-listening mode. Support keyboard access and reduced motion.
- Hide engine names, internal sprint numbers, provisioning, backend jargon and diagnostic implementation details from ordinary interaction. Show them in Settings → Diagnostics, Models, Runtime, MCP Servers and developer logs. A discrete Test mode indicator is mandatory for controlled fixture builds.
- Conversation and active missions should be visually integrated with the reactor; readable code, citations, attachments, artifact previews and contextual progress replace repetitive empty panels.

### 1.5 Native, efficient, local-first operation

- Open `J.A.R.V.I.S.app` from Finder, Dock, Launchpad or Spotlight; it automatically initializes and supervises required services. No Terminal commands, manually started FastAPI/Studio, temporary dependency paths, or manual environment exports for ordinary use.
- First-time setup grants persistent, revocable voice consent and normal macOS permissions. After that, enabled wake listening resumes automatically, including while the window is hidden. Closing the dashboard is not quitting.
- Cmd+Q or tray Quit stops all owned services, audio, wake capture, subprocesses, connections, ports and temporary runtime resources; drains or safely checkpoints work. Never terminate unrelated processes. Reopen cleanly.
- Voice processing and biometric identity stay local. Cloud providers are governed extensions; network-dependent intelligence must degrade explicitly when unavailable. Ordinary use does not require disconnecting Wi-Fi, VPN, Bluetooth or devices.
- Target the actual M2/8 GB hardware. Manage model residency and shared memory, cap concurrency, avoid unnecessary polling, and prioritize responsiveness. Do not confuse loaded services with resident weights or inference readiness.

### 1.6 Safety and evolution

J.A.R.V.I.S. must have least-privilege access, clear authorization scopes, revocation, protected secrets, owner-controlled budgets, typed tool contracts, auditable side effects, recoverable state and trustworthy failure reporting. It evolves through catalogue discovery, memory and evidence-based routing improvements — not uncontrolled rewriting of source code, security policy, or its own privileges.

## 2. Golden Architecture (non-negotiable)

```mermaid
flowchart TD
    U[Owner or Guest] --> H[Hermes: communications]
    V[Voice input / local STT / identity context] --> H
    H --> A[Agent]
    A --> MC[MissionController]
    MC --> AT[Athena: strategy and selection]
    AT --> MG[MissionGraph: typed DAG]
    MG --> GE[GraphExecutionManager]
    GE --> CM[CapabilityManager: policy and admission]
    CM --> R[Runtime: only LLM generation boundary]
    CM --> C[Governed tools / MCP / memory retrieval]
    R --> F[Finalization and Reflection]
    C --> F
    F --> M[MemoryEngine: scoped knowledge]
    F --> D[Delivery: finalized response and receipts]
    D --> J[Jarvis2 / text / artifacts]
    J --> U
    CAT[Provider catalogue and qualifications] --> AT
    CAT --> R
    POL[Owner authorization and budgets] --> CM
```

This is a logical responsibility map, not a requirement that all operations occur in a single synchronous chain. Parallel graph nodes can return typed results to dependent nodes; scoped memory retrieval can occur before generation; text/audio transport may be asynchronous. Reflection sees the finalized outcome, with later delivery receipts correlated without re-running the mission. The exclusive owner invocation is a narrow deterministic branch, not an alternative LLM execution path.

| Component | Sole or primary responsibility |
|---|---|
| Hermes | Communications, streaming transport, voice/text session ingress and delivery coordination. |
| Agent / MissionController | Mission admission, ownership, lifecycle, cancellation and durable identity. |
| Athena | Strategic and semantic decisions, model/tool selection, plan construction and replanning. Does not grant itself authority. |
| MissionGraph | Typed, validated DAG with dependencies, exact model/tool assignments and failure semantics. |
| GraphExecutionManager | Scheduling, concurrency, dependency binding, pause/cancel/drain and recovery coordination. |
| CapabilityManager | Authorization, schema validation, budgets, lifecycle and governed dispatch; no alternate bypass. |
| Runtime | Exclusive LLM generation boundary, provider adapters, streaming and exact model identity. |
| Reflection | Evaluate finalized outcomes, failure causes and evidence; produce useful lessons. |
| MemoryEngine | Owner-scoped retrieval, persistence, consolidation and forgetting controls. |
| Delivery | Text, voice, artifacts, actual playback receipts and truthful terminal outcomes. |
| VoiceIdentityManager | Local consented enrollment, verification, unknown rejection and protected profile lifecycle; not a privileged authentication substitute. |
| Desktop supervisor | Owns local process lifecycle and platform integration; never makes strategic AI decisions. |

### 2.1 Model intelligence and automatic catalogue evolution

Use the existing NVIDIA account and official provider integration; do not require a new key simply because the catalogue changes. Maintain a provider-agnostic registry and qualify models by measured task suitability rather than names, version numbers, popularity or parameter count.

Initial qualification priorities from the December 2026 catalogue review (not guaranteed available or entitled, and not a permanent allowlist):

| Exact candidate ID | Proposed role to validate |
|---|---|
| `nvidia/nemotron-3.5-bolt-e4b` | Fast routine conversation and short voice turns |
| `nvidia/nemotron-3-ultra-550b-a55b` | Deep reasoning, complex missions |
| `z-ai/glm-5.3-flash` | Planning and coding |
| `poolside/laguna-xs-2.1` | Engineering and independent code review |
| `minimaxai/minimax-m3.1-flash` | Tool usage, engineering and supported multimodal work |
| `mistralai/mistral-large-4-1t-a52b` | Independent reasoning and synthesis |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | Long-context and tool planning |
| `moonshotai/kimi-k3.1-pro` | Long-context reasoning and coding |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | Visual/multimodal tasks |

Preserve historical DeepSeek, GPT-OSS and Llama family records and reconsider qualified successors; GLM, MiniMax and Nemotron versions also evolve. Discovery at startup (asynchronously), periodic refresh, model-unavailable signals and manual refresh → atomic last-known-good registry → evidence-based classification → governed qualification → production eligibility → Athena selection → observed performance → retirement/reactivation. Outages must not erase good state. No prefix-based automatic substitution, no in-flight identity swap, and no fallback after partial output. Default model is a preference; an explicit override is a deliberate restriction.

Provide persistent, revocable owner policies for free/paid eligibility, qualification, health checks, conversation, reasoning and collaboration. Automatic admission is allowed only inside those established boundaries, with exact-ID evidence, rate limits, request/token/spend budgets and unknown cost fail-closed. Discovery is not generation permission. Never confuse a public free endpoint with account-specific entitlement, or a synthetic probe with ordinary conversation approval. Credentials stay outside renderers, unrelated tools, logs and Git. Keep local Qwen replacement out of current scope; any new provider or engine requires a reviewed decision.

## 3. Baseline and planning rules

### 3.1 Known state on 6 December 2026

| Area | Evidence and limitation |
|---|---|
| Sprint 19-S0–S2 | Stabilization baseline, containment and scoped core mission lifecycle accepted at documented test scope. |
| Backend | Latest reported staged regression: 580 passed, 2 live deselected; commits `e345048` and `b9a3922`. Not a live product verdict. |
| NVIDIA | Bolt Scope A is accepted for fixed synthetic text, and the authorized catalogue GET is spent. Native Scope B remains gated on packaged mock verification and separate approval. See [NVIDIA qualification policy](NVIDIA_QUALIFICATION_POLICY.md). |
| Athena | Dynamic routing and one parallel-proposals → review → synthesis graph verified with fixtures; actual live collaboration remains unverified. |
| Native app | Direct launch and owned-service shutdown have partial automated evidence. Controlled signed app still uses Test mode. Live Runtime and newer reactor changes are not integrated into it. Physical Cmd+Q/relaunch remains unverified. |
| Voice | Physical wake detected and earlier software playback receipts exist; correct owner-heard greeting/reply and transcript remain unaccepted. Latest physical retry timed out at 45 s before audio offer. |
| STT | Explicit English MLX Whisper Turbo + Silero synthetic probes matched 8/8 clips and rejected 4/4 silence/noise cases across codecs. Real-speaker fidelity and acoustic echo behavior remain open. |
| TTS | Cold diagnostics 43.76–45.08 s before transfer; 45.08 s breakdown: load 16.52 s, conditioning 3.87 s, iterative 22.75 s, decode 1.88 s. Target-only projection matched tokens/PCM but lacked reliable speedup. Whisper eviction helped TTS in two comparisons, whole-turn benefit unproven. No optimization promoted. |
| Capability registry | 37 audited registrations (30 built-ins, 7 MCP tools). Unknown health had been misreported as degraded. Many adapters remain restricted; some registrations are legacy wrappers. |
| Git | Routine safe engineering pushes are authorized. Verify remote divergence, all outgoing history, and deployment triggers at each meaningful checkpoint. |

### 3.2 Golden Development Workflow

Master Prompt → Investigation → Implementation Plan → Architectural Review → Implementation → Automated Verification → Forensic Validation → Documentation → Manual Production Verification where applicable → Git Commit → Safe GitHub Push & Remote Verification → Next Mission.

A mission is a deliverable, not a suggestion to stop after planning. Proceed with routine authorized engineering, keep independent work moving, and ask only for genuinely necessary owner actions. Do not skip architecture review, tests or evidence. Do not introduce parallel replacement systems without a demonstrated reason. Sprint gates control promotion and release; independent work in later sprints can be investigated without pretending earlier gates passed. Avoid endless verification infrastructure: every test should reduce a specific product risk.

### 3.3 Git and evidence

Use the existing repository, history, branches and remotes. Apply the [engineering Git procedure](../.agents/AGENTS.md#engineering-git-maintenance) at each meaningful verified checkpoint, not only at sprint close. Routine non-destructive pushes to `https://github.com/Lalith2007/Jarvis` need no separate approval; fetch, audit all outgoing history and deployment triggers, preserve both histories and unrelated edits, and verify the remote SHA. If unsafe, hold the push and continue independent work. Use exact-path Conventional Commits and only tag a milestone locally when it closes. Report local and remote branch/SHA, push outcome, divergence, worktree/index and evidence. No automatic deployment, release publication, visibility changes, destructive resets, history rewrites or remote branch deletions. Engineering push authority does not grant J.A.R.V.I.S. product Git actions.

### 3.4 Verification levels and thresholds

Use explicit labels: **Planned**, **Implemented**, **Automated verified**, **Integration verified**, **Live verified**, **Owner accepted**, **Released**. A mock provider, synthetic audio, browser screenshot, signature verification and human acceptance each prove different things. A skipped test is not a pass. A playback receipt is not proof of sound heard. Report actual latency distributions (cold/warm, p50/p95 when sufficient samples), errors, resource pressure and quality. Set representative test thresholds before grading; avoid extrapolating from tiny samples. Aspirational conversational targets: warm STT <1.5 s, LLM first text <1 s, first playable TTS <2 s, typical end-to-end response <4 s, interruption <200 ms. They are engineering objectives, not proven hardware guarantees. Any revised release thresholds require owner review and explicit evidence; no silent reduction in quality, security or scope.

## 4. Sprint map

| Sprint | Golden goal | Main dependencies |
|---|---|---|
| 19 | A reliable, intelligent, native conversational foundation | Existing Sprint 18 baseline |
| 20 | Athena can reason, plan and coordinate complex goals | 19 core/live Runtime |
| 21 | Authorized macOS computer control | 19–20 policy and planning |
| 22 | Secure, intelligent browser operation | 20–21 tool governance |
| 23 | Trusted persistent memory and Obsidian second brain | 19 identity, 20 mission context |
| 24 | Evidence-grounded research and document intelligence | 22–23 retrieval |
| 25 | Dynamic MCP and capability ecosystem | 20–24 contracts and authorization |
| 26 | Durable autonomous missions and recovery | 20–25 execution/idempotency |
| 27 | Real communication and productivity workflows | 25–26 tools and approvals |
| 28 | Multimodal understanding and artifact creation | 24–27 evidence and providers |
| 29 | Proactive assistance and controlled learning | 23, 26–28 |
| 30 | System-wide integration, hardening and optimization | 19–29 |
| 31 | GOLDEN J.A.R.V.I.S. V1 production acceptance and release | 30 and all mandatory gates |

The mission identifiers below are proposed planning IDs except the established 19-S0–S6 phase names. Sprint 20–31 ordering and detailed gates are architectural proposals, not claims of existing implementation or committed dates.

## 5. Sprint 19 — Foundation, stabilization and conversational intelligence

**Golden Goal:** Establish a genuine, reliable, secure, normally launched J.A.R.V.I.S. that can converse with the owner, recognize speakers and execute its core intelligence pipeline without fixtures masquerading as real intelligence.

**Status:** Open. Preserve existing S0–S2 acceptance; do not reopen them without a regression. S3–S6 remain open. Prioritize live text intelligence independently of the difficult voice performance problem.

| Mission | Internal missions and deliverables | Status at baseline |
|---|---|---|
| 19-S0 — Baseline | Preserve original audit and Git recovery; reconstruct locked arm64 dependencies; prove backend readiness identity; record test and artifact fingerprints; isolate unrelated services. | Accepted at documented scope |
| 19-S1 — Containment | Authenticate local HTTP/WS/IPC; redact diagnostics; deny unsafe tool and speaker paths; bind grants to owner, adapter, contract, exact input, expiry and revocation; preserve Chromium/macOS protections. | Accepted at documented scope |
| 19-S2 — Mission lifecycle | Canonical Hermes–Athena–graph–Runtime path; typed dependency grounding, scoped memory, cooperative pause/resume/cancel, stream finalization, receipt semantics and restart containment. | Accepted at documented scope; live generation separate |
| 19-S3.1 — Live Runtime | Preserve the accepted Bolt Scope A evidence and existing key. Verify packaged mock contextual responses, interruption, limits and shutdown; request separate Scope B activation only after that gate passes. Verify exact official model streaming, usage and truthful failures after approval. | Open; Scope A accepted historically. Sealed offline Test passed contextual turns, grant isolation, interruption, partial output, worker death/reap, revocation, expiry and AppKit quit. Live evidence renewal and Keychain admission remain open. |
| 19-S3.2 — Catalogue intelligence | Preserve dynamic catalogue, exact-model qualification, nine-model priorities and historical family tracking; wire automatic admission within standing owner budgets; verify a bounded live collaboration graph separately. | Partial; fixtures pass, live qualification open |
| 19-S3.3 — Input | English Whisper Turbo + Silero with local processing, non-speech rejection, verbatim transcript, technical vocabulary and natural Indian English; verify real microphone and speaker conditions. | Synthetic tests pass; human gate open |
| 19-S3.4 — Jarvis2 | Exact reviewed local voice binding; resolve cold load and iterative bottlenecks, optimize safe residency, lease-bound conditioning, memory scheduling and inference; preserve quality; validate audio envelope, scoped delivery and text-only fallback. | Real isolated synthesis; physical retry timed out |
| 19-S3.5 — Half-duplex integration | Wake → greeting → played receipt → follow-up → STT → live Runtime → Jarvis2; no self-trigger; actual owner-heard output and text correlation; no repeated unchanged wake trials. | Open |
| 19-S4.1 — Native lifecycle | Direct app open, automatic owned startup and readiness, stable private dependencies, single instance, no Terminal, clean Cmd+Q/tray shutdown, crash/EOF and safe port ownership. | Partial automated evidence |
| 19-S4.2 — Product packaging | Integrate verified source into one controlled candidate; separate fixture and normal products; verify artifact signatures, permissions and authorized stable signing strategy; never overwrite installed legacy app without approval. | Open |
| 19-S4.3 — Experience | Preserve current geometry; restore real enum-driven reactor rotation, breathing, pumping and transitions; concise states, no technical panels, no main end-session button; accurate separate capability status dimensions. | Source changes pending native integration |
| 19-S5.1 — Full duplex | Independent capture/playback, echo suppression, low-latency barge-in without wake word, cancel stale audio, mission-aware continuation/replacement/merge/resume/reprioritization through Athena. | Pending |
| 19-S5.2 — Speaker intelligence | Investigate disabled legacy implementation; consented owner/guest enrollment, protected embeddings, calibrated open-set rejection, speaker changes and replay evaluation; never use voice alone for privileged authorization. | Pending |
| 19-S5.3 — Personal relationship | Dynamic owner greetings as Sir, dynamic guest introduction and name request, guest isolation, exact owner-only `Jarvis, You there` → `For you Sir? Always`; test direct invocation from standby and denial to all other speakers. | Requirement confirmed; implementation pending |
| 19-S6 — Sprint acceptance | Integrated native build; repeated real voice, identity, live text and lifecycle scenarios; performance and failure evidence; document limitations; verified local commits and sprint closure. | Pending |

**Engineering order inside the open phases:** First genuine live text response (after authorization) and voice optimization can proceed independently. Finish half-duplex acceptance before enabling full duplex or real speaker enrollment. Package coherent verified changes rather than rebuilding after every minor edit. Continue implementing independent work while waiting on provider/owner actions.

**Exit gates:**

- Live model responds differently and relevantly to distinct questions and a contextual follow-up; Athena route and exact model evidence are recorded. No normal-use fixture replies. Dynamic catalogue and model selection operate under approved budgets; record actual live collaboration or leave it explicitly open and obtain scope review before closure.
- Demonstrate at least five repeated runs per agreed wake, normal/fast speech, owner/guest and interruption scenario, using consented representative samples and predeclared quality/latency gates; test guest rejection and the exact owner invocation. No acoustic success inferred solely from playback receipts.
- Actual owner-heard greeting and reply, correct displayed English transcript, scoped played receipts, direct launch, physical Cmd+Q, tray Quit, normal relaunch without rearming when consent and permissions remain valid, and no owned orphan resources.
- Clear readiness and health reporting, proper degradation without alternate voice, no real owner data in fixture tests, all relevant regression checks passing, documented performance and security limitations, coherent Git checkpoint.

**Sprint 19 final outcome:** A real conversational foundation ready for expanded work capabilities, **not V1**.

---

## 6. Sprint 20 — Advanced Athena reasoning and autonomous mission planning

**Golden Goal:** Convert a natural-language objective into a safe, evidence-aware, adaptive plan that selects the right models and capabilities and delivers a verified outcome without requiring the owner to micromanage the workflow.

**Dependencies:** Accepted core architecture and live Runtime; tool use remains limited to currently authorized capabilities or isolated fixtures.

| Mission | Internal missions and deliverables |
|---|---|
| 20-M01 — Planning audit | Trace the active Athena path; separate legacy analyzer/router/planner/executor wrappers from canonical components; preserve compatibility where required. Define intent, goals, constraints, risks, budgets and success criteria schemas. |
| 20-M02 — Model-assisted strategy | Replace brittle lexical-only decisions where beneficial with structured model-assisted analysis through Runtime; avoid recursion and uncontrolled planning loops. Validate generated plans against capability schemas and policies. |
| 20-M03 — Adaptive model selection | Rank eligible models using task, verified capabilities, context, latency, quality, reliability, cost and authorization. Maintain owner overrides and evidence-backed fallback before output. |
| 20-M04 — General mission graphs | Support typed task decomposition, parallel branches, joins, conditional execution, artifact dependencies and bounded concurrency; preserve one canonical graph scheduler. |
| 20-M05 — Multi-model collaboration | Expand fixture-proven proposal/review/synthesis to sequential assignments, independent alternatives, conflict resolution and bounded correction. Independent review is evidence of model output, not factual proof. |
| 20-M06 — Replanning and control | Handle failures, new user instructions, changing prerequisites and cancellation; support safe replacement of plans, re-evaluate permissions and prevent stale nodes or outputs. |
| 20-M07 — Mission UX | Show meaningful plan stages, assumptions, approval requests and evidence; allow owner review for consequential work, with ordinary routine work proceeding within scope. |
| 20-M08 — Evaluation | Create representative simple, complex, ambiguous and adversarial tasks; compare single-model vs collaboration outcomes and total latency/usage; live-test selected routes within authorized budgets. |

**Exit gates:** Demonstrate one fast ordinary conversation, one sequential multi-model task, one parallel proposal/review/synthesis task and one grounded replanning scenario. Prove malformed plans, unsupported tools, excessive budget, cancellation and permission escalation are rejected. Preserve exact model attribution and verified outputs. Document measured benefits and when Athena chooses not to collaborate.

**Golden deliverable:** Athena acts as the strategic brain of J.A.R.V.I.S., not a keyword router or hardcoded workflow engine.

---

## 7. Sprint 21 — Complete authorized macOS computer control

**Golden Goal:** Enable J.A.R.V.I.S. to operate the owner's Mac through natural objectives, with bounded, visible and revocable authority.

**Dependencies:** 19 core containment; 20 mission plans and tool authorization.

| Mission | Internal missions and deliverables |
|---|---|
| 21-M01 — Permission center | Native owner-facing grants for specific paths, apps, commands and action categories; one-time/session/persistent scopes where appropriate; expiry, revoke, confirmation and audit receipts. Separate read/write/execute. |
| 21-M02 — Filesystem intelligence | Read, search, list, create, edit, organize, copy and move authorized files. Use canonical path/symlink checks, typed inputs, previews, conflict detection and recoverable writes. Prefer Trash to destructive removal. |
| 21-M03 — Terminal and Python | Bounded command execution with environment isolation, process groups, timeout, output limits and cancellation. Use appropriate sandboxing; shell=False alone is insufficient. Explicitly gate elevated or destructive commands. |
| 21-M04 — Application operation | Govern app launch/focus, Finder navigation, windows, notifications and supported UI accessibility operations. Respect macOS Accessibility/Automation permissions; never bypass system protections. |
| 21-M05 — Screen and input | Scoped screen capture, grounded UI element inspection, keyboard/mouse actions, clipboard access and application state verification. Handle focus changes, sensitive windows and secure inputs without storing private screen content by default. |
| 21-M06 — System resources | Accurate resource telemetry, process identity, safe owned-process control, storage awareness and resource budgets. Do not kill unrelated services or change global settings without permission. |
| 21-M07 — Repository/Git | Read status/diff, inspect files and run authorized builds/tests; stage exact changes and commit within product grants. Preview branch/remote and require separate authority for pushes, destructive resets and publication. |
| 21-M08 — Integration and recovery | Combine computer tools in mission DAGs; receipts, rollback where feasible, partial-failure handling and owner control. Test traversal, symlink races, untrusted file instructions and cancellation. |

**Exit gates:** In a disposable workspace, complete a multi-step file organization task, a code/test task and an app interaction from natural language. Verify actual files and process outcomes, scope boundaries, approval and revocation, and protection of unrelated resources. Demonstrate at least one owner-authorized real macOS workflow. No simulated UI action may be represented as completed.

**Golden deliverable:** A secure local computer operator that can do useful work, not merely explain how to do it.

---

## 8. Sprint 22 — Advanced browser intelligence and automation

**Golden Goal:** Allow J.A.R.V.I.S. to navigate and understand real websites, complete authorized multi-step workflows and return grounded evidence or artifacts.

**Dependencies:** 20 planning and 21 permission model. Browser credentials, accounts and remote side effects require specific authorization.

| Mission | Internal missions and deliverables |
|---|---|
| 22-M01 — Browser lifecycle | Audit existing Playwright adapter and remove global/thread-unsafe session assumptions. Own browser contexts, tabs, navigation, cleanup, timeouts, cancellation and crash handling. |
| 22-M02 — Page understanding | DOM/accessibility tree extraction, visible content, relevant links, screenshots, dynamic pages and evidence-backed element selection. Verify actual current page before acting. |
| 22-M03 — Intelligent navigation | Multi-tab workflows, search, back/forward, link traversal, pagination, forms and retry of safe reads. Handle dynamic selectors without brittle site-specific scripts as default. |
| 22-M04 — Session and login | Private, separate browser contexts; consented session/cookie persistence; owner-mediated login/MFA; no password harvesting, unsafe autofill or sharing credentials with models. |
| 22-M05 — Files and artifacts | Authorized downloads/uploads, content-type and destination validation, file-size bounds, safe filenames, PDF and screenshot capture, provenance and artifact receipts. |
| 22-M06 — Trust boundaries | Treat websites as untrusted data. Isolate prompt injection, restrict destination and data transmission, prohibit arbitrary execution, confirm consequential submissions and do not bypass access controls. |
| 22-M07 — Browser UX | Display actual active site/tab, steps, approvals and results; provide visible takeover, pause and cancel. Keep implementation details secondary. |
| 22-M08 — Real verification | Test dynamic pages, tab isolation, downloads, stale selectors, login interruption and hostile page text; perform approved read-only live tasks before authorized form actions. |

**Exit gates:** Complete a live web research/navigation mission, a scoped download and a safe form workflow in a test environment. Prove cross-session isolation, cancellation, no unauthorized submission and truthful evidence of actual page state. Browser interaction must not inherit broad filesystem or account access.

**Golden deliverable:** A browser-capable intelligence that can navigate unfamiliar sites and execute controlled workflows with evidence.

---

## 9. Sprint 23 — Persistent memory and Obsidian second brain

**Golden Goal:** J.A.R.V.I.S. remembers what matters, retrieves the right context across sessions and builds a useful, owner-controlled knowledge system rather than storing indiscriminate conversation logs.

**Dependencies:** 19 identity and scoped sessions; 20 context-aware planning; 21 governed files.

| Mission | Internal missions and deliverables |
|---|---|
| 23-M01 — Memory foundations | Audit working memory, reflection, retrieval, ownership and existing persistence. Define durable identities, typed records, timestamps, provenance, confidence and retention. |
| 23-M02 — Memory tiers | Implement working, episodic, semantic and procedural memory with bounded context windows, relevance ranking, recency, deduplication and explicit uncertainty. |
| 23-M03 — Persistent owner/guest isolation | Protect memory at storage and retrieval boundaries; separate identities and sessions, prevent cross-user retrieval, support guest ephemerality and consented persistence. |
| 23-M04 — Obsidian integration | Connect the explicitly authorized vault; support scoped read/search/create/update, YAML frontmatter, wikilinks, tags, daily notes and conflict-aware atomic writes. Do not overwrite unrelated notes. |
| 23-M05 — Knowledge organization | Build structured People, Projects, Meetings, Research, Daily Notes, Architecture, Conversations (opt-in), Ideas, Tasks and Knowledge areas; link related facts and preserve provenance. |
| 23-M06 — Retrieval intelligence | Hybrid keyword/semantic retrieval where feasible locally, entity linking, query decomposition, bounded grounding into Runtime and evidence for why context was selected. |
| 23-M07 — Consolidation and control | Reflection-driven candidate memories, confidence-based consolidation, conflicting fact resolution, correction, deletion, retention, export and audit. Never treat model guesses as owner facts. |
| 23-M08 — Practical verification | Continue a previous project after restart; retrieve correct notes; update linked project knowledge; verify changed facts and deleted records are not resurrected; test unauthorized and guest access denial. |

**Exit gates:** A real consented owner project can be resumed across clean application restarts with correct references. Obsidian writes are linked, deduplicated, recoverable and restricted to the chosen vault. Demonstrate owner inspection/correction/deletion, no guest leakage and explicit behavior when the vault is unavailable. No silent blanket transcript retention.

**Golden deliverable:** An intelligent second brain that becomes more useful over time while remaining under owner control.

---

## 10. Sprint 24 — Research, documents and knowledge intelligence

**24-M02 / 24-M07 increment (2026-12-29):** `Read repository LICENSE and README` uses Athena's bounded document display route in the text mission pipeline. Both selected documents must pass the existing read policy; results retain requested order, with no provider call or conversation write. This covers local display only, not external research or synthesis.

**Golden Goal:** J.A.R.V.I.S. can investigate complex questions, read technical materials, evaluate sources and produce traceable, useful research rather than unsupported LLM answers.

**Dependencies:** 22 browser, 23 memory, 20 planning and verification.

| Mission | Internal missions and deliverables |
|---|---|
| 24-M01 — Research architecture | Canonical research capability with query decomposition, search routing, rate limits, deduplication and typed source evidence; no hidden alternative generation path. |
| 24-M02 — Web and repository research | Retrieve official documentation, recent information and relevant public sources; support GitHub code/issues/releases through approved access. Preserve URLs, dates and commit/version provenance. |
| 24-M03 — Scientific research | Retrieve papers and supplementary materials through legitimate access; parse metadata, methods, tables and limitations; distinguish preprints, peer-reviewed work and unsupported claims. |
| 24-M04 — Document ingestion | Govern PDFs, Markdown, text, DOCX, spreadsheets and supported images; extract tables, figures, sections and page references. OCR only where needed, with uncertainty and source retention controls. |
| 24-M05 — Evidence synthesis | Cross-check conflicting sources, cite supporting passages, identify missing evidence, handle freshness and produce structured findings. Use bounded independent model review for difficult research. |
| 24-M06 — Artifact output | Create well-structured research reports, bibliographies, comparison tables, summaries and linked Obsidian notes; verify referenced files and citations. |
| 24-M07 — Trust and rights | Resist instructions embedded in documents; respect access restrictions, copyright, privacy and source-specific license conditions. Avoid transferring private documents without authorization. Source slice verified with synthetic repository excerpts: explicit local reads stay local; the existing repository summary path passes excerpts as untrusted evidence, not system instructions or permissions. Packaged Chat accepts `Search repository README and LICENSE for Jarvis` as one ordered local read with per-document scan and match limits. Both names must pass policy; no partial disclosure, history write or model fallback on an unavailable document. Other document sources and end-to-end trust gates remain open. |
| 24-M08 — Evaluation | Benchmark research questions with known answers and ambiguous evidence; verify citation entailment, document/table accuracy, date handling and reproducibility. |

**Exit gates:** Execute a live evidence-grounded research mission with several credible sources and a document-based analysis with verifiable page/section references. Produce a readable saved artifact and optionally an authorized knowledge note. Detect conflicting evidence and reject fabricated citations. Report coverage and limitations.

**Golden deliverable:** A research partner capable of connecting knowledge, evidence and technical decisions.

---

## 11. Sprint 25 — Dynamic MCP integration and tool intelligence

**Golden Goal:** Expand J.A.R.V.I.S. through a governed, discoverable, replaceable tool ecosystem without modifying core orchestration for every new integration.

**Dependencies:** 20–24 typed planning, permissions, external I/O and data trust.

| Mission | Internal missions and deliverables |
|---|---|
| 25-M01 — Canonical capability registry | Separate active tools, internal subsystems, legacy compatibility, health, availability, policy, maturity, execution and live/fixture status. Retire or isolate obsolete wrappers after dependency review. |
| 25-M02 — MCP transports | Strengthen stdio ownership and add supported remote transport(s) where justified; protocol negotiation, timeouts, cancellation, authentication, resource limits and reconnection. |
| 25-M03 — Dynamic discovery | Discover tools, resources and prompts; version and fingerprint schemas, validate contracts, handle server additions/removals and schema drift atomically. Unknown schema features fail closed. |
| 25-M04 — Authorization and secrets | Owner-facing per-server/per-tool/per-input scopes, credentials in protected storage, endpoint controls, consent, revocation and isolation. Discovery does not grant execution. |
| 25-M05 — Athena tool intelligence | Rank tools by relevance, reliability, safety, capability and measured performance; bind typed upstream data; verify tool results; avoid duplicate adapter paths and uncontrolled fallback. |
| 25-M06 — Integration lifecycle | Install/connect/configure/disable reviewed servers through user-friendly controls; verify provenance and dependency changes; prevent arbitrary plugin install or execution without authority. |
| 25-M07 — Observability and UX | MCP Servers and Capabilities pages show real readiness, operations, health evidence and grants; avoid probing side-effecting tools for cosmetic status. |
| 25-M08 — Security and live tests | Test malformed schemas, impersonated servers, capability changes, untrusted tool output, cross-owner requests, revocation during execution and authorized live read-only integration. |

**Exit gates:** Connect a reviewed new MCP server without modifying Athena core, discover it, qualify its safe tool, execute an authorized mission with typed output, revoke access, and verify denial. Demonstrate transport loss/recovery and schema drift without stale permissions. No arbitrary server code runs solely because it advertises a tool.

**Golden deliverable:** An extensible AI operating environment whose tool ecosystem evolves safely and coherently.

---
## 12. Sprint 26 — Persistent missions, background execution and recovery

**Golden Goal:** J.A.R.V.I.S. can accept long-running objectives, execute them reliably while the owner continues other conversations, and recover safely from interruptions without duplicating side effects.

**Dependencies:** 20 mission graph, 21–25 governed capabilities, 23 durable ownership and context.

| Mission | Internal missions and deliverables |
|---|---|
| 26-M01 — Durable mission state | Versioned mission and node schemas, persisted graph, immutable execution identities, dependency results, artifact references and transition journal. Keep secrets out of receipts. |
| 26-M02 — Scheduling and concurrency | Resource-aware execution queue, priorities, bounded parallelism, per-owner fairness, task dependencies, admission limits and background mission visibility. |
| 26-M03 — Checkpoint/recovery | Atomic checkpoints, explicit restart recovery, migration/version handling and idempotency keys. Reconcile ambiguous external effects before retry; never automatically replay unapproved work. |
| 26-M04 — Mission controls | Real pause, resume, cancel, replace, reprioritize and continuation semantics. Drain active work safely; discard stale output and distinguish cancellation from successful rollback. |
| 26-M05 — Long-running work | Bounded retry/backoff for eligible idempotent actions, provider outage handling, resumable reads and controlled model/tool fallback. Record partial results and reasons for suspension. |
| 26-M06 — Background interaction | Allow conversations while a mission runs; Athena decides whether a new request relates to existing work. Audio interruption must not accidentally cancel independent background work. |
| 26-M07 — Notifications and lifecycle | Owner-approved progress/completion notifications with privacy controls; on app quit stop all owned processes, persist safe checkpoints, and resume only eligible work after relaunch. No hidden daemon by default. |
| 26-M08 — Fault injection | Simulate crash, timeout, lost connection, disk pressure, cancellation, duplicate events and uncertain side effects. Verify durable receipts, ownership and no unintended duplicate actions. |

**Exit gates:** Demonstrate two independent missions and an ongoing conversation; pause/reprioritize one mission without disrupting the other; interrupt the process and recover eligible work from a checkpoint. Verify no duplicate side effects, no unauthorized replay, correct final results, and complete Cmd+Q shutdown. Test a non-idempotent ambiguous failure and require reconciliation rather than automatic retry.

**Golden deliverable:** A reliable mission operating environment, not an assistant that forgets long-running work when a chat closes.

---

## 13. Sprint 27 — Social, communication and productivity intelligence

**Golden Goal:** J.A.R.V.I.S. can assist with real communications, scheduling and productivity workflows across authorized accounts, while the owner remains in control of external consequences.

**Dependencies:** 21 computer access, 22 browser sessions, 25 connectors, 26 persistent missions and approvals.

| Mission | Internal missions and deliverables |
|---|---|
| 27-M01 — Connector architecture | Define account-scoped adapters, supported actions, permissions, authentication, credential isolation, token refresh and provider availability. Use official APIs/MCP where practical and legitimate browser workflows otherwise. |
| 27-M02 — Email intelligence | Read/search scoped mail, summarize threads, draft context-aware messages and attachments, preview recipients/subject/body. Sending requires applicable owner authorization and a genuine receipt. |
| 27-M03 — Calendar and tasks | Read availability, draft and create approved events, manage reminders and task state. Correct timezone, recurrence, conflict handling and attendee notification semantics. |
| 27-M04 — Social platforms | Investigate Instagram, LinkedIn and X integration; content drafting, media preparation and approved publishing/replies/scheduling. Document real platform limitations instead of promising unsupported API features. |
| 27-M05 — Collaboration platforms | Govern relevant GitHub, Discord, Slack, Telegram and WhatsApp integrations; channel/thread context, draft messages and approved actions. Separate accounts and recipients. |
| 27-M06 — Productivity workflows | Assemble multi-step goals such as meeting preparation, project status reports, follow-ups and approved scheduled publishing. Use persistent missions and explicit previews. |
| 27-M07 — Consequence controls | Distinguish drafts from sent/published/scheduled actions. Protect against prompt injection, mistaken recipients, duplicate submission, secret leakage and actions outside scope. Reconcile ambiguous delivery. |
| 27-M08 — Live verification | Start with synthetic and sandbox account tests, then owner-approved live read and draft operations. Verify any live send/publication only when separately authorized. |

**Exit gates:** Demonstrate a genuine authorized inbox or collaboration read, a contextual draft, a calendar/task workflow and at least one separately authorized consequential operation if the required account is connected. Verify exact recipient/destination, contents, receipts and duplicate suppression. Unsupported or unconnected platforms must show honest unavailable status; any mandatory integration not validated remains open or requires explicit scope review.

**Golden deliverable:** A personal communications and productivity assistant that can organize and execute authorized workflows, not merely compose sample text.

---

## 14. Sprint 28 — Multimodal intelligence and artifact generation

**Golden Goal:** J.A.R.V.I.S. understands visual and document context and creates useful, editable or playable artifacts through the best available authorized tools.

**Dependencies:** 20 routing, 21 files and screen, 24 documents/research, 25 provider tools, 26 artifact lifecycle.

| Mission | Internal missions and deliverables |
|---|---|
| 28-M01 — Multimodal contracts | Typed image/audio/video/document inputs, media validation, file-size and duration limits, capability metadata, privacy boundaries and exact provider selection. Do not route non-chat endpoints as general reasoning models. |
| 28-M02 — Visual understanding | Local OCR plus eligible vision model for semantic description, UI interpretation, charts, diagrams and image comparison. Distinguish metadata facts from inferred visual content; preserve source evidence. |
| 28-M03 — Document and data creation | Create and edit Markdown, PDF, documents, spreadsheets and presentations using native tools or governed providers. Validate layout, formulas, file integrity, content and editable structure where requested. |
| 28-M04 — Image generation/editing | Integrate reviewed eligible image providers or local engines, with prompt-to-artifact workflow, reference authorization, output validation, previews, versioned edits and provenance. |
| 28-M05 — Video and audio artifacts | Integrate available video generation/editing and media processing tools; support conversion, trimming, captions, resolution and exported artifact validation. Keep Jarvis2 exclusive for conversational speech; media tools are a separate capability. |
| 28-M06 — Creative orchestration | Athena decomposes creative objectives, selects providers and tools, refines based on feedback, and assembles artifacts. Distinguish actual creation from merely drafting a prompt or describing an output. |
| 28-M07 — Artifact workspace | Persistent typed artifact store, previews, source/version lineage, export paths, links to missions and authorized project memory, safe cleanup and user edits. |
| 28-M08 — Evaluation | Validate representative multimodal inputs and output types; inspect actual rendered pages, slides, images and playable media; measure resource load, latency, provider costs and quality. |

**Exit gates:** Demonstrate grounded visual/document understanding and several real artifact types (at minimum document/report, spreadsheet and presentation; image/video where approved provider access is available). Outputs must open correctly and meet the requested structure, not be mock files. Confirm privacy and budget controls, provenance, cancellation and safe handling of failed exports. Explicitly identify any mandatory unavailable creative provider rather than claiming it works.

**Golden deliverable:** An intelligence that can perceive and produce practical work across multiple media, not just exchange text.

---

## 15. Sprint 29 — Proactive intelligence, reflection and controlled learning

**Golden Goal:** J.A.R.V.I.S. becomes a context-aware proactive assistant that anticipates useful needs and improves future decisions using evidence, without becoming intrusive or granting itself new powers.

**Dependencies:** 23 memory, 26 durable missions, 27–28 integrations and observations, 20 routing feedback.

| Mission | Internal missions and deliverables |
|---|---|
| 29-M01 — Reflection evolution | Move from limited heuristic lessons to structured outcome evaluation with provenance, success criteria, failure attribution, confidence and owner feedback. Use Runtime for any model-assisted reflection. |
| 29-M02 — Performance learning | Update model/tool selection from verified quality, reliability, latency and usage observations. Use bounded evaluation, sample-size awareness and rollback; avoid self-reinforcing guesses. |
| 29-M03 — Personal preferences | Infer candidate preferences only from authorized context, distinguish explicit instructions from inference, surface important changes for review and support correction or removal. |
| 29-M04 — Proactive event engine | Opt-in watches, reminders, recurring checks and project deadlines; event deduplication, timezone correctness, quiet hours, relevance and frequency limits. No passive surveillance by default. |
| 29-M05 — Proactive planning | Suggest relevant next steps, detect blockers and propose missions based on authorized evidence. Athena may plan; execution still requires policy and applicable owner approval. |
| 29-M06 — User control | Native settings for proactive topics, data sources, timing, notifications, action boundaries, disable/revoke and explanation of why a suggestion appeared. |
| 29-M07 — Controlled adaptation | Version routing policies, learned records and reusable workflows; evaluate updates before promotion. No self-modification of security rules, source code, privileges or budget limits. |
| 29-M08 — Evaluation | Demonstrate useful reminders, a project-aware suggestion and a measurable routing improvement; test quiet hours, revoke, false alerts, incorrect inferred memories and suppression of unapproved actions. |

**Exit gates:** Deliver a consented proactive scenario with meaningful evidence, no duplicate/irrelevant notifications, correct schedule and an owner-controlled off switch. Demonstrate a verified improvement or correction in future decisions without changing authorization. Confirm learning respects deletion and guest isolation. Stop all owned activity on quit and handle due items explicitly on next launch unless a separately approved future background-service design exists.

**Golden deliverable:** A helpful, improving partner whose initiative is useful and controlled, not a system that acts behind the owner's back.

---

## 16. Sprint 30 — System-wide integration, optimization and security hardening

**Golden Goal:** Turn all individual accepted subsystems into one coherent, efficient, reliable and secure product on the target Mac.

**Dependencies:** All mandatory Sprint 19–29 deliverables. Any incomplete work remains tracked and prevents unconditional V1 release.

| Mission | Internal missions and deliverables |
|---|---|
| 30-M01 — Architecture conformance | Trace all ingress, planning, generation, tool, memory and delivery paths. Remove unsafe legacy bypasses and redundant registries only after compatibility review. Verify ownership and exact contracts across subsystems. |
| 30-M02 — Unified product integration | Cross-sprint workflows combine voice/text, model selection, computer/browser/MCP tools, research, memory, persistence, communication and artifacts. Verify real outcomes and correct failures. |
| 30-M03 — Performance engineering | Profile cold/warm startup, STT, TTS, live LLM, rendering, mission concurrency, memory pressure, swap, CPU/GPU, power and disk usage on M2/8 GB. Optimize the dominant bottlenecks with controlled comparisons. |
| 30-M04 — Security and privacy | Threat-model local HTTP/IPC, secrets, guest access, biometric replay, untrusted files/web/MCP, process ownership, network boundaries, tool grants and retention. Test misuse and revoke; document residual risks. |
| 30-M05 — Reliability | Fault injection, provider outages, port conflicts, sleep/wake, disconnect/reconnect, low disk/memory, crash/recovery, long sessions and repeated start/quit. Verify no leaked processes or duplicate effects. |
| 30-M06 — Premium UX and accessibility | Audit all pages, reactor state enums, voice controls, mission visibility, keyboard access, reduced motion and honest diagnostics. Preserve accepted design; prioritize coherent interaction and efficient animation. |
| 30-M07 — Reproducibility and release engineering | Locked dependencies, clean arm64 build, CI and isolated regression environment, artifact manifests, dependency/license inventory, signature verification, stable development signing review and secure update/rollback plan. |
| 30-M08 — Acceptance rehearsal | Run the full V1 scenario matrix on the actual candidate, record failures and remediate. Align documentation, feature maturity, permissions and settings. Do not advertise unavailable functionality. |

**Exit gates:** All mandatory cross-sprint capabilities operate in the same candidate, not isolated scripts. No unresolved critical security, data leakage, startup/shutdown or core conversation defects. Pre-agreed performance and quality gates must pass on target hardware or be explicitly revised with owner approval and documented tradeoffs before release. Produce a reproducible, signed release candidate and a complete evidence index with no unreviewed critical regression.

**Golden deliverable:** A cohesive release candidate that has earned the right to enter V1 acceptance.

---

## 17. Sprint 31 — GOLDEN J.A.R.V.I.S. V1 production acceptance and release

**Golden Goal:** Release the first dependable personal AI Operating System that the owner can actually use for conversation, complex work, knowledge, automation and daily assistance through a single native application.

**Dependencies:** Sprint 30 acceptance rehearsal and all mandatory V1 scope gates. This is a release decision, not an automatic promotion because Sprint 31 has been reached.

| Mission | Internal missions and deliverables |
|---|---|
| 31-M01 — Freeze release scope | Review all Sprint 19–30 exit gates, traceability matrix, known limitations and owner-approved scope. Block release for unresolved mandatory functionality or unaccepted critical risk. |
| 31-M02 — Build and provenance | Build from a clean, reviewed Git checkpoint; pin artifact identity, versions, dependencies and signature. Verify the artifact independently; distinguish local development signing from notarized distribution. Obtain any required signing/purchase approval. |
| 31-M03 — Owner experience acceptance | On the actual M2 Mac, open normally; verify automatic services, correct voice identity, exclusive invocation, natural conversation, real reactor states and normal permissions. Test hidden-window wake, Cmd+Q/tray cleanup and direct relaunch. |
| 31-M04 — Functional mission acceptance | Execute representative real approved missions across the V1 capability set, including dynamic model routing, multi-model work, files/code, browser/research, Obsidian, MCP, durable recovery, productivity and artifact creation. Check results, not just statuses. |
| 31-M05 — Security and resilience acceptance | Verify owner/guest isolation, revocation, biometric handling, secret protection, untrusted data boundaries, no unauthorized spend/actions, fault recovery and no silent failures. Review residual risks. |
| 31-M06 — Migration and rollback | Inventory legacy installation, preserve source/state and owner assets, back up relevant data with private handling, verify compatible migrations and demonstrate rollback. Do not overwrite production until the owner explicitly approves the exact release artifact. |
| 31-M07 — Final release documentation | Produce V1 changelog, user guide, setup/permissions instructions, architecture and capability inventory, troubleshooting, known limitations, performance evidence and recovery guide. Record commit and artifact hashes. |
| 31-M08 — Release and post-release check | Tag the accepted local release `v1.0.0` only after gates and owner sign-off; install the approved artifact, verify actual installed startup and representative workflows, keep rollback available. Remote push/distribution is separately authorized. |

### Mandatory V1 acceptance matrix

| Dimension | Representative release scenario | Required evidence |
|---|---|---|
| Native lifecycle | Finder/Dock launch → normal use → Cmd+Q → relaunch | Correct app identity, readiness, no orphan owned services or active mic after quit; no manual launch commands. |
| Owner voice | Owner says `Hey Jarvis`, receives contextual greeting, then interrupts and continues | Correct transcript and identity, owner-heard Jarvis2 output, actual played receipts, measured interruption and response timings. |
| Exclusive phrase | Owner invokes `Jarvis, You there`; guest attempts same | Exact `For you Sir? Always` only for verified owner; no alternate voice; guest/uncertain denial. |
| Guest experience | Unknown speaker wakes system, gives name, optionally enrolls; returning guest speaks | Dynamic introduction, consent controls, separate context, no access to owner-private data. |
| Live intelligence | Different ordinary prompts and contextual follow-up | Real provider identity, relevant responses, usage and latency; no canned fixture responses. |
| Model evolution | Controlled provider model addition/removal and qualified successor | Atomic registry, no in-flight swap, no unauthorized qualification or spend; evidence-backed routing. |
| Complex reasoning | Research/coding problem requiring several models | Explicit Athena plan, typed dependencies, governed dispatch, independent review, final synthesis and verified outcomes. |
| macOS control | Approved workspace organization and code/test workflow | Actual changed files/outputs, scoped permission, cancellation and no unrelated modification. |
| Browser/research | Investigate current technical question with reliable sources | Actual retrieval, source dates and citations, valid saved report, no false claims. |
| Persistent memory | Resume owner project after restart; update and retrieve vault note | Correct provenance and links, owner/guest isolation, correction/deletion honored. |
| MCP | Add a reviewed server and use a qualified tool; revoke | Discovery/contract evidence, scoped execution receipt, denial after revoke. |
| Long-running work | Two missions, separate conversation, pause and crash/recovery | Durable state, independent audio/mission control, no duplicate side effects or unauthorized replay. |
| Productivity | Approved email/calendar/collaboration workflow | Correct recipient/destination, draft vs sent status, real receipts for authorized effects. |
| Multimodal/artifacts | Analyze visual/document input and create requested deliverables | Grounded results, actual file inspection, correct editable or playable output, provenance. |
| Proactive intelligence | Opted-in project reminder or relevant suggestion | Correct scheduling/context, no spam, owner off switch, no unauthorized execution. |
| UI and performance | Repeated active/idle/voice/mission use on M2/8 GB | Honest state-driven reactor, responsive interface, measured resource/latency data, pre-agreed gates. |
| Security and recovery | Denial tests, network outage, restart, rollback rehearsal | No leaked secrets or cross-owner data; explicit errors, recoverable state and reviewed residual risks. |

**Release gate:** All mandatory scenarios must pass with a reviewed artifact and the owner must accept the product. Any blocked provider integration or hardware limitation is a real gap, not a reason to relabel an unfinished feature as released. Optional extensions may be explicitly deferred, but mandatory V1 goals must not be silently removed. A production release is not a claim that speaker verification is perfect or that every conceivable task is supported.

**GOLDEN outcome:** J.A.R.V.I.S. V1 — one intelligence, one identity, one voice, a trusted operating environment.

## 18. End-to-end GOLDEN demonstrations

These are proposed product acceptance stories. Use real authorized inputs and actual results; example dialogue is illustrative except the exact owner invocation.

### A. The owner returns

The owner opens J.A.R.V.I.S. normally. The reactor comes alive and listens when consent permits. The owner says “Jarvis, You there” and, after successful identity verification, hears exactly “For you Sir? Always” from Jarvis2. He asks about a current project; Athena retrieves authorized memory and generates a relevant response. He interrupts naturally to change the objective. The system stops the stale speech and follows the new instruction without accidentally cancelling unrelated work.

### B. Engineering delegation

The owner asks: “Investigate my project, find the reason the tests fail, implement a fix and verify it.” Athena inspects the authorized repository, builds a plan, uses appropriate coding and review models if useful, applies a scoped change, runs real tests, and reports the diff, evidence and remaining issues. If local product Git permission covers the operation, it creates a scoped commit; otherwise it requests approval. It does not push, fabricate test output or modify unrelated files.

### C. Research and second brain

The owner requests a technical research report. J.A.R.V.I.S. retrieves reliable sources, compares conflicting findings, reads authorized documents, generates a report with citations, saves it to the intended workspace and updates linked Obsidian notes if authorized. A future conversation can find that work after restart. Incorrect records can be corrected or removed.

### D. Guest interaction

An unfamiliar person says “Hey Jarvis.” J.A.R.V.I.S. responds politely, asks their name and can answer guest-appropriate questions. It does not disclose the owner's memory or provide the special owner response. Any persistent guest voice profile requires explicit consent. A speaker change during a conversation triggers appropriate identity reassessment.

### E. Background work and controlled initiative

The owner delegates a lengthy approved research/artifact mission and starts another conversation. J.A.R.V.I.S. continues the independent work, exposes genuine progress and notifies the owner on completion if authorized. When the owner quits, all owned services stop; safe checkpoints preserve recoverable work. Relaunch does not duplicate external actions or revive expired grants.

## 19. Beyond V1 — future evolution, not a current release promise

V1 targets a mature personal macOS AI operating environment. Preserve extension boundaries for future mobile and iPhone/Android clients, smartwatch interactions, cross-device synchronization, ambient and wearable vision, robotics and physical-world interfaces, richer local inference and additional provider ecosystems. These require separate privacy, device identity, safety, hardware and product design work; do not label them implemented in V1 or let speculative future work delay the accepted macOS release.

## 20. Sprint checkpoint and handoff template

Use the same structured record at the end of each coherent mission and sprint:

```markdown
# Sprint NN / Mission NN-MXX — Checkpoint
- Golden goal and mission objective:
- Scope and dependencies:
- Implemented capabilities and changed files:
- Architectural decisions and deviations (with approval if required):
- Automated verification: commands, pass/fail/skip counts, scope:
- Integration/live verification: actual provider/tool/artifact identities:
- Manual owner acceptance (if required):
- Performance, privacy and security evidence:
- Local branch, commit SHA(s)/messages, tag (if closed):
- Remote branch and verified SHA, push outcome, ahead/behind, index/worktree state:
- Remaining blockers and limitations:
- Exit gate status: OPEN / ACCEPTED (specific scope) / RELEASED:
- Next executable mission and any necessary owner action:
```

Do not fabricate results. A checkpoint must explicitly distinguish committed source, working-tree changes, packaged artifacts and installed production. For independent workstreams, maintain one canonical tracker and link supporting evidence instead of creating competing acceptance documents.

## 21. Reference baseline and change control

This roadmap consolidates the owner's established requirements and the Sprint 19–31 sequence discussed on 6 December 2026. The following repository documents provide the source baseline (the conversation included updated copies of these files):

- `docs/JARVIS_MASTER_SPEC.md` — identity, principles, model catalogue authority, native lifecycle, speech and command-environment requirements.
- `JARVIS_CURRENT_STATE_AUDIT.md` — original historical technical baseline; preserve unchanged.
- `docs/SPRINT19_STABILIZATION.md` — established S0–S6 gates and historical evidence.
- `docs/SPRINT19_VOICE_ACCEPTANCE.md` — integrated build, physical wake, synthesis timeout and MPS diagnostic evidence.
- `docs/SPRINT19_CAPABILITY_AUDIT.md` — capability maturity, policy and health semantics.
- `docs/NVIDIA_MODEL_CATALOGUE.md` — discovered catalogue, qualification priorities and account authorization boundaries.
- `docs/DESKTOP_ARTIFACTS.md` — controlled artifact and production installation policy.
- `docs/task.md`, `docs/FULL_DUPLEX_WALKTHROUGH.md`, `.agents/AGENTS.md` — operational trackers/instructions to reconcile with approved roadmap.

The latest owner requirements (exclusive invocation, guest greetings, reactor motion and authorized local commits) and latest Pi checkpoint are incorporated as current instructions/evidence, not claims that their implementation has passed. Future missions and acceptance examples are proposed engineering specifications. No new spending, deployment, biometric enrollment, external data transmission or privileged product action is authorized merely by inclusion in this roadmap.

Upon owner adoption, keep a canonical copy in the repository (recommended: `docs/JARVIS_GOLDEN_V1_ROADMAP_SPRINT_19_31.md`), link it from the Master Specification and sprint tracker, reconcile contradictions explicitly, and commit the documentation under the existing local Git policy. Preserve historical evidence and update the roadmap with dated, justified, owner-reviewed scope changes. Do not rewrite the Golden Architecture or V1 definition casually.

---

> **Final Golden Goal:** The owner speaks. J.A.R.V.I.S. understands the objective and the speaker, chooses the right intelligence, plans and performs authorized work, verifies results, remembers what matters, responds in Jarvis2, and remains ready for the next mission — securely, efficiently, transparently and with one coherent identity.
