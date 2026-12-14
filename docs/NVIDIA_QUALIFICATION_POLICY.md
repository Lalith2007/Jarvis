# NVIDIA portfolio qualification and use

Policy for Sprint 19 native intelligence and proposed 20-M03/M05/M08. This document approves no traffic. Family names, discovery, published free routes, and observations are not dispatch grants.

## Initial Bolt run

The owner attested to free Bolt access on the existing account, no paid credits or automatic paid overage, and authorized at most two fixed synthetic qualification requests plus three fixed synthetic conversation turns only after qualification (≤128 output tokens each). The prior snapshot was not recoverable. On 2026-12-07, the separately authorized single official catalogue GET succeeded: 32 exact IDs, including Bolt. The exact snapshot and integrity pin are retained in owner-private storage. The GET authorization is spent.

**Scope A passed on 2026-12-07** through `backend/nvidia_operator.py trial-bolt`: one `42` qualification plus three fixed set/recall/replace turns, one at a time with durable per-request reservations and no retries. The exact model, assistant completion and usage matched on all four requests. Reported prompt/output counts were 41/3, 39/2, 63/2 and 87/2; times for these buffered Runtime requests were 2,910 / 342 / 256 / 298 ms. No private input, fallback, or paid-use indication. Account billing was not independently queried and token counts are not billing evidence. The marker prevents repeat trials; no second qualification was attempted. The operator wrote an owner-private `scope-a-bolt-v1/acceptance.json` and settled `attempts.jsonl`. An `observed_chat` receipt alone does not pass Scope A. These results cover synthetic non-streaming text on the exact route only. They do not authorize Scope B or mount the record as native authority.

## One shared qualification path, explicit capability evidence

Use the existing catalogue and `StandingQualification` scheduler. The nine priorities are order hints, not a static allowlist. Each candidate must be an exact available catalogue identity with a reviewed endpoint contract and free entitlement for that exact route. Bind evidence to the declaration, exact destination, reviewed request shape, probe class and version, and expiry. Recheck at reservation and dispatch. Changed, disappeared, or retired entries cannot inherit evidence or authorization, even across family revisions. Use one audited implementation per **protocol/capability class**, with small reviewed per-route configuration. A chat pass proves CHAT only. Tools qualification returns a typed synthetic proposal; it cannot run a tool. Vision tests use generated innocuous fixtures under separate approval; coding tests use synthetic benign tasks, never the owner workspace. Proposed scheduling defaults are one request in flight, ≥60 s between starts, ≤5 starts per rolling day and ≤128 output tokens per request, subject to tighter account/owner limits. Save a request reservation before dispatch. Stop on billing or quota indicators, an unknown contract, redirects, identity mismatch, malformed usage, or ambiguous completion. No provider cost is inferred from token counts.

| Priority exact ID | First evidence after basic chat | Proposed use after separate grant | Public exact free route in saved review |
|---|---|---|---|
| `nvidia/nemotron-3.5-bolt-e4b` | Three-turn scoped text continuity and streaming | Initial routine conversation | Documented |
| `nvidia/nemotron-3-ultra-550b-a55b` | Bounded reasoning task and independently scored answer | Complex reasoning or final synthesis | Documented |
| `z-ai/glm-5.3-flash` | Typed synthetic plan plus benign code reasoning | Strategic planning and engineering | Unconfirmed; hold |
| `minimaxai/minimax-m3.1-flash` | Benign code/planning fixture; vision separately | Engineering proposal | Documented |
| `mistralai/mistral-large-4-1t-a52b` | Independent review against a fixed rubric | Structured review or synthesis | Documented |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | Reasoning and verified context bands | Text escalation where justified | Documented |
| `poolside/laguna-xs-2.1` | Benign code analysis and typed structured output | Engineering proposal or review | Documented |
| `moonshotai/kimi-k3.1-pro` | Verified context bands and clean bounded streaming | Long-context analysis | Unconfirmed; hold |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | Synthetic still-image understanding; video separately | Scoped multimodal reasoning | Documented |

Public evidence is historical, not account-level permission. The only live trial was the specific Bolt A run. None of the nine are authorized for ordinary traffic. Extra capability classes in the table are planned, not implemented by the present chat probe. Unsupported provider fields stay off; a documented exact-route setting such as Ultra's non-thinking chat control goes in reviewed configuration, not inferred defaults. Compare latency and reproducible quality before promoting a role. No automatic fallback after partial output; no automatic paid or cross-model fallback at all for the authorized Bolt A run.

### Consolidated free-only portfolio authorization draft (not active)

Proposed scope: one `observed-chat-v1` synthetic qualification attempt per admitted exact route, no ordinary traffic. Request one consolidated approval only after reviewing the saved exact catalogue identity, request contract and existing account's free entitlement for every included route. Do not make another catalogue GET. Bolt is excluded because Scope A is complete. GLM `z-ai/glm-5.3-flash` and Kimi `moonshotai/kimi-k3.1-pro` remain pending exact free-route evidence, not permanently excluded.

| Conditional exact route | Proposed request shape | Qualification and max attempts |
|---|---|---|
| `nvidia/nemotron-3-ultra-550b-a55b` | `disable_thinking` only if verified for this route | `observed-chat-v1`, 1 |
| `minimaxai/minimax-m3.1-flash` | plain chat only if reviewed | `observed-chat-v1`, 1 |
| `mistralai/mistral-large-4-1t-a52b` | plain chat only if reviewed | `observed-chat-v1`, 1 |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | plain chat only if reviewed | `observed-chat-v1`, 1 |
| `poolside/laguna-xs-2.1` | plain chat only if reviewed | `observed-chat-v1`, 1 |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | plain text only if reviewed; no images | `observed-chat-v1`, 1 |

Budget: ≤48 hours from approval, ≤6 starts total, one in flight, ≥60 seconds between starts and ≤5 starts per rolling 24 hours, including prior shared-journal starts in that interval. Only the fixed synthetic `42` probe to `https://integrate.api.nvidia.com/v1/chat/completions`; ≤4,096 estimated serialized input units and ≤128 output tokens per request. Expiry, revocation, budget exhaustion or changed reviewed evidence block dispatch. Stop the batch on billing, quota, entitlement, wrong model, missing/malformed usage, unexpected completion, transport ambiguity, or incomplete journal. No retries, redirects, aliases, proxies, private inputs, refresh or fallback. A pass records `observed_chat` only; it does not qualify reasoning, tools, vision, long context or collaboration.

`backend/nvidia_operator.py portfolio-tick --catalogue PATH --catalogue-sha256 REVIEWED_SHA256` uses a separately approved owner-private `portfolio-approval-v1.json`, verifies the retained exact snapshot, and admits at most one request per invocation. Reinvoke only at the next eligible interval. Starts/settlements share the locked durable journal and survive restart; editing an in-use grant cannot reset its count. `revoke` removes the approval, not the journal. The 48-hour batch does not widen the standing one-hour grant or Scope A; the portfolio command is not called by ordinary app startup. Verified with mocks only; no approval, scheduler timer, or live dispatch is active.

## Native usage and activation gates

Scope B stays off. After app-trusted record loading, native broker, Settings, input-provenance and mock verification, request a separate Settings opt-in. Proposed initial limit: 15 minutes, 10 turns, estimated serialized input ≤4,096 with conservative envelope, output ≤128, ≤3 recent finalized pairs from the same grant. Initially admit only intentionally submitted typed chat. Accepted English transcripts need their own same-capture provenance and grant option; never send raw audio, guest/owner templates, vault, files, hidden memory or tool payloads in the initial lane. B consumes its own budget. Expiry, opt-out, user/session change, disconnect and quit revoke authority; do not attempt to recall an upstream request already received.

The source-only Runtime channel uses an inherited unnamed Unix socketpair to a separate broker worker with child-only fixture credentials. The shared process owner strips inherited credentials, supervises one child without restart, denies admission after worker exit and reaps only that child on teardown. The idle worker exits at its own grant deadline. Cancellation, missing or zero usage, and truncated completion cannot finalize a reply; interruption closes the owned channel rather than reopening it. The IPC envelope does not pick a model or grant. No named socket or HTTP listener exists.

`backend/app/providers/hosted_evidence.py` verifies the original saved catalogue and the complete Scope A receipt with its eight matching journal entries against independent release pins. The saved records were checked against the accepted catalogue digest, exact Bolt ID, trial date and the four independently documented usage pairs. Public source does not carry owner-private release pins or allow a runtime override. The reader fails closed without pins. With reviewed pins, it preserves the original observation timestamp and returns only a CHAT observation, not generation authority, a billing assertion, or a signed native launch verdict. It rejects private-file permission violations, changes to pinned evidence and expired evidence. The seven-day window expired on 2026-12-14. Keep the accepted historical pass, do not widen freshness silently, and do not repeat Scope A to unblock the mock lane.

The private Hermes ingress accepts strict text-only `DesktopTypedInput`; public `ChatRequest`, raw strings, attachment fields and claimed transcript origin cannot select it. The schema does not prove a native submit event. Electron broker supervision, application-bound evidence admission, trusted submission, broker-only Keychain loading, Settings approval/budget/expiry/revocation and the packaged mock gate remain open. Do not let renderer flags, copied mock observations, shell defaults or inherited environment create dispatch authority. No source test authorizes or proves live traffic or native GUI approval.

Future ordinary models enter via a reviewed task/usage authorization, not by changing Bolt's initial default or weakening its Scope B gate. Athena chooses among independently eligible models. Routine turns use one model. Reasoning, multimodal inputs and each collaboration stage need appropriate evidence and an independent reservation. Reserve the complete stage budget before dispatch and report exact model provenance. A model's recommendation does not authorize tools, publication, or private input.
