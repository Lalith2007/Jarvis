# Reactor motion — source candidate

The accepted dashboard layout, SVG cage, guides, ticks, rings and proportions stay in place. No new animation dependency, canvas, WebGL or JavaScript animation loop. This source candidate does not replace the signed Sprint 19 acceptance app.

## State and motion

[`ReactorState`](../frontend/src/components/reactor/reactor-state.ts) drives both the status label and the SVG. Shutdown takes precedence over activity; active playback takes precedence over work and microphone indicators. Scoped Planning/Executing events refine a pending turn, not background animations or estimated progress. Fast stages may pass between observations; the UI does not hold them open for effect.

| State | Signal | Motion |
| --- | --- | --- |
| `initializing` | Native startup | One gentle inner-ring fade-in. |
| `standby` | Awake between turns, or readiness not reported in browser mode | Dimmer instrument; the core breathes every 6.4 seconds. |
| `online` | Desktop ready, no active work or listening | Steady cyan, slow 44-second outer orbit. |
| `listening` | Native listening readiness or actual renderer capture | Slow inner-ring pulse; measured mic level adds a small expansion when available. Native wake readiness alone is not a mic level. |
| `thinking` | Pending request or speech processing | Slow outer orbit with a 13-second counter-rotating inner ring. |
| `planning` | Scoped mission event before Athena builds the plan | Inner segments advance a quarter-turn in two steps, with holds. Not a percentage. |
| `executing` | Scoped mission event before the graph runs | Six-second inner sweep against the slow outer orbit. |
| `speaking` | Audio source started | Brighter center and inner halo expand with the output signal sampled at 20 Hz. Silence stays still; input audio never drives this state. |
| `interrupted` | Reply cancelled or started playback stopped before natural completion | One short inner-ring displacement and settle; returns to the underlying state. |
| `unavailable` | Readiness or operation failed, with no active work to display | Muted, dim and still. |
| `shutting_down` | Native shutdown signal | Rings and center contract and fade in sequence, without changing layout. |

The OS reduced-motion preference **or** Settings → **Reduce reactor motion** disables rotation, pulses, level scaling and transitions. Labels and state-specific tones remain. Microphone controls remain immediate and separate from the reactor animation.

## Implementation and verification

1. Resolve one presentation state from native readiness, voice status and scoped mission events; assert badges and visuals agree.
2. Animate existing SVG layers with CSS transforms and opacity. Meter only already-started audio, stopping the meter on completion or interruption. Leave consent, capture gates, synthesis and delivery receipts intact.
3. Verify all requested states with a labeled loopback browser fixture. Check fixed layout through transitions, 390 px width, keyboard focus, reduced motion and tone-driven playback. Run lint, TypeScript/Vite, frontend tests and the isolated backend suite.
4. Before promotion, separately verify real native startup, shutdown, audio playback and performance under simultaneous inference. Keep the current signed app available for owner acceptance.

**Measured on MacBook Air M2, 8 GiB:** headless Chromium, 1440 × 900, three 3-second samples per state. Both renderers delivered roughly 60 `requestAnimationFrame` callbacks/s. Compared with the accepted renderer, median main-thread task time rose from **32 → 81 ms** per 3 s Online and **46 → 99 ms** Listening. Candidate JS heap was **3.9–5.0 MiB**. These are browser fixture measurements, not GPU utilization, peak unified memory or native inference contention. **49 frontend and 554 backend tests passed**; two live backend tests were excluded.

Playback used a generated waveform, not Jarvis2 or the system microphone. The test captured a software `played` receipt, not proof of owner audibility.
