# Native dashboard reactor

The desktop dashboard mounts the [approved V2 renderer](REACTOR_PROTOTYPE.md) only in the existing reactor slot. Layout, chat, navigation, status labels, microphone controls and compact Intelligence reactor are unchanged. Three.js `0.185.1` ships in a lazy local chunk. The transparent canvas is decorative and ignores pointer input; no HUD, preview controls, demo, simulated audio or CDN is included in the desktop rendering path. The web dashboard still uses the SVG.

## State and audio

[`reactor-state.ts`](../frontend/src/components/reactor/reactor-state.ts) is the authority for the label and canvas. Shutdown takes precedence; started playback takes precedence over mission work and microphone activity. Planning and Executing reflect scoped mission events. Fast stages may pass before a frame paints; the UI does not extend them. The same V2 profiles supply Initializing, Online, Standby, Listening, Thinking, Planning, Executing, Speaking, Interrupted, Unavailable and Shutting down.

Listening uses the existing capture meter only while armed; native wake readiness has no renderer mic amplitude. Speaking uses only the existing playback RMS meter, gated on `source.start()`. The shader smooths attack and release. No change to consent, mic-off, Jarvis2 conditioning, synthesis, or delivery receipts.

## Rendering budget and fallback

The OS preference or Settings → **Reduce reactor motion** removes continuous animation, parallax, and audio-driven movement while keeping state poses and labels. Hidden and offscreen instances pause. Auto starts at Balanced, lowers pixel and geometry budgets on slow frames, and can recover to Balanced. If Low still averages more than 34 ms per frame over two consecutive sampling windows, the canvas is disposed and the existing SVG remains for that mount. WebGL failure or loss also shows the SVG; a restored context replaces it only after a successful frame. Shutdown can fade when visible; reduced motion, hidden shutdown, and unmount dispose without waiting for the animation. No shutdown delay is added.

## Verification and remaining gate

**December 13, 2026:** 54 renderer tests, ESLint, TypeScript, Vite build and the no-build preview regression passed. Tests cover state precedence and scoped mission events, mic/playback meter gating, fallback/recovery, reduced motion, cleanup and the unchanged compact variant. The preview also verified state rendering, amplitude response, WebGL recovery, mobile layout and transparent embedding.

Compared the retained SVG candidate with a disposable, strictly verified ad-hoc signed copy that changed only the renderer build. Both used Electron, ANGLE Metal, synthetic app storage, a local backend and no voice provision. At 1280 × 820 CSS pixels and DPR 2 on the 8 GiB MacBook Air M2, key dashboard element bounds and sampled styles matched. The two lanes each completed five typed repository-search missions and exercised Settings, Diagnostics, motion preference persistence, microphone-off status and AppKit quit. Both owned backends exited and released the loopback port. The hologram recovered from forced WebGL context loss, stopped drawing on an injected visibility change, and switched to SVG on sustained throttled frames after downshifting to Low. No native renderer HTTP requests left the local backend origin.

| Short paired sample | SVG | Hologram (Balanced, 658 × 537 target) |
|---|---:|---:|
| Frames/s, five seconds Online | 60.0 | 60.0 |
| Frame interval p95 | 17.3 ms | 17.7 ms |
| Renderer task time | 64.9 ms/s | 62.6 ms/s |
| Sampled JS heap | 8.8 MiB | 9.3 MiB |
| Median submit-to-displayed local mission, five turns | 15.0 ms | 11.7 ms |

Host swap was 1,900.7 MiB before and after this pair. These are short samples, not throughput improvements, GPU-memory measurements or thermal qualification. The installed application and existing acceptance bundles were not replaced.

The remaining release gate is a matched renderer-on/off run during consented capture, pinned STT, authorized Jarvis2 MPS/FP16 synthesis, and mission execution on the 8 GiB M2. Keep the 45-second cooperative synthesis deadline; record timing and pressure, not private inputs. A software quit test does not verify physical Cmd+Q or audible native playback. No further visual design changes are planned for this phase.
