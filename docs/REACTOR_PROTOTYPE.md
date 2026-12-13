# Cinematic reactor: V2 visual review

Standalone refinement of `reactor.html` using the supplied state concept screenshots as a palette and motion reference. The native reactor, Golden Architecture, consent controls, Jarvis2 binding and app bundle are unchanged. The standalone page does not use a provider, capture the microphone, or start playback. Native integration needs owner visual approval.

## Run it locally

From the repository root:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
```

- [Visual review and controls](http://127.0.0.1:8765/reactor.html?preview=1). **Start demo** plays each labeled state once, ending in shutdown. **Stop** holds the selected state and clears simulated audio; manual state selection ends the demo. In Listening or Speaking, **Simulated amplitude** can be driven manually or by the demo's synthetic envelope. Select another state or restart after shutdown.
- [Standalone on black](http://127.0.0.1:8765/reactor.html).
- [Transparent embedding](http://127.0.0.1:8765/reactor.html?transparent=1). The canvas composites premultiplied alpha; the HUD is omitted.

Requires WebGL 2 and access to the exact Three.js `0.185.1` module and core file on jsDelivr. No build step, Blender dependency or persistent state. Stop a server you started with Ctrl+C. `CONFIG` holds geometry budgets, exposure and bloom, quality limits, per-layer state profiles and the synthetic demo envelope. Clips and stills are for review only and are not loaded by the page.

## API

```js
const r = window.reactor;
r.setQuality('balanced');                // auto | high | balanced | low
r.setIntensity(0.85);                     // finite values clamp to [0, 1]
r.setState('PLANNING');                   // accepts every specified state
r.setSpeaking(true);                      // visual-only convenience; no audio is started
r.setAudioAmplitude(0.4);                 // visible only in listening/speaking; finite [0, 1]
r.setSpeaking(false);                     // returns speaking to online in this prototype
r.setListening(true);                     // matching false transition only from listening
r.setReducedMotion(true);                 // cannot override macOS/browser reduce motion
r.setState('SHUTTING_DOWN');              // dissipates, then releases WebGL resources
// r.dispose()                           // immediate and idempotent
```

Invalid states, quality levels and nonfinite numbers are ignored. Interrupted briefly disrupts the field, then returns to the previous visual profile without inventing a state transition. Reducing motion stops the continuous renderer loop and removes parallax, flicker and moving pulses; the opt-in demo can still step through static state poses. A lost WebGL context stops drawing and shows a status message until recovery. Hidden and offscreen renderers pause; shutdown still releases resources. In preview mode, the controls can start a fresh instance after disposal.

## Rendering and measured scope

Three batched line draws and one points draw build the 412 core strands, 14 paired orbital lanes, 24 broken energy streams, and roughly 5,400–13,700 outer line segments and sparks depending on quality. Layered shell radii, uneven belts and varied glyph widths give the shell depth without a grid. Bloom is suppressed over the brightest sharp pixels to keep edges visible. Auto starts at Balanced, steps down on sustained low frame rate and can recover to Balanced. The render target has a pixel cap. There is no per-particle CPU animation.

| State | Motion and geometry cue |
|---|---|
| Initializing | Dispersed fragments converge and reveal in staggered order. |
| Online | Orbital planes rotate at independent rates around a stable knot. |
| Standby | The shell contracts slightly and breathes slowly in deep blue. |
| Listening | Turquoise ripples travel inward; amplitude compresses the field. |
| Thinking | Violet inner strands churn rapidly, with faster axial precession. |
| Planning | Amber double-lane paths tilt and separate into clearer bands. |
| Executing | Bright green pulses travel along orbital pathways. |
| Speaking | Smoothed amplitude expands the core and shell, drives outward waves, raises fragment brightness and bloom, and accelerates rotation. |
| Interrupted | An orange-red displacement decays back to the preceding profile. |
| Unavailable | The field contracts, dims to crimson, and nearly stops. |
| Shutting down | Cool gray fragments separate and fade before resource disposal. |

## M2 measurements

Chrome 158 headless, ANGLE Metal, Apple M2 MacBook Air (8 GiB), 1080 × 760 CSS-pixel viewport with preview controls. Each cell is a separate five-second sample after a short settle period. Speaking used a fixed simulated amplitude of 0.78. Every sample averaged **60.0 FPS** with a **16.7–16.8 ms p95 frame interval**. Values below are p95 WebGL GPU draw times (19–20 non-disjoint samples per cell); they are not whole-system GPU timings.

| Tier | Online (DPR 1) | Thinking (DPR 1) | Executing (DPR 1) | Speaking (DPR 1) | Speaking (DPR 2) |
|---|---:|---:|---:|---:|---:|
| High | 1.01 ms | 1.18 ms | 1.11 ms | 1.14 ms | 2.16 ms |
| Balanced | 0.91 ms | 0.78 ms | 0.95 ms | 0.92 ms | 1.31 ms |
| Low | 0.78 ms | 0.94 ms | 0.78 ms | 0.86 ms | 0.80 ms |

Renderer main-thread task time was about 44–57 ms per second, with sampled JS heap about 3.5–5.4 MiB. Host swap usage rose from 888 MiB to 1,334 MiB across the wider measurement, screenshot and screencast run; this system-wide change cannot be attributed to the reactor alone. These are short browser measurements, not a sustained native 60 FPS, thermal, STT or synthesis claim.

Browser verification used byte-matched copies of the two pinned CDN modules, a disposable profile and loopback HTML. It checked all 11 demo states in order, the changing speech envelope, stopping and restarting, amplitude clamping, quality resize and Auto's downshift and recovery with throttled frame callbacks. Other checks covered preview and system reduced motion, lost-context recovery, hidden suspension and shutdown, keyboard focus, a 390 px viewport, and alpha compositing (four transparent corners and a visible core). The review assets in `frontend/release/reactor-preview/v2/` are local browser captures: 11 full-size stills, a contact sheet and a 22-second sequential clip. None is native or real voice evidence.

## Native gate (not implemented)

After approval, use pinned locally bundled Three.js and feed the renderer from `frontend/src/components/reactor/reactor-state.ts` and the existing trusted voice envelopes. The native state resolver remains authoritative: actual microphone capture or playback start must precede the corresponding activity. Use the existing reactor as fallback, preserve shutdown and reduced motion, and compare paired reactor-on/off runs for frame times, CPU/GPU load, host pressure, native STT and authorized Jarvis2 synthesis on the M2. Verify shutdown and packaged behavior before considering replacement. Do not build another numbered product candidate or replace the installed application for this preview.
