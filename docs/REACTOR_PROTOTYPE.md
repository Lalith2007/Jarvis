# Cinematic reactor: visual review prototype

This prototype is standalone. The existing native reactor, Golden Architecture, consent controls, Jarvis2 binding and app bundle are unchanged. No provider, microphone or playback connection is opened. Native integration is gated on owner visual approval.

## Run it locally

From the repository root:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
```

- [Visual review and controls](http://127.0.0.1:8765/reactor.html?preview=1). Change **State**, **Quality**, **Intensity**, or **Reduce motion**. In Listening or Speaking, **Test amplitude** feeds a deliberate visual-only input.
- [Standalone on black](http://127.0.0.1:8765/reactor.html).
- [Transparent embedding](http://127.0.0.1:8765/reactor.html?transparent=1). The canvas composites premultiplied alpha; the HUD is omitted.

Requires WebGL 2 and access to the exact Three.js `0.185.1` module and core file on jsDelivr. No build step, Blender dependency or persistent state. Stop the server with Ctrl+C. `reactor.html` keeps the palette, geometry, optics, quality tiers, interpolation and state presets in `CONFIG`.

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

Invalid states, quality levels and nonfinite numbers are ignored. Interrupted applies a brief decaying disruption; the next state still comes from the caller. Reducing motion stops the continuous frame loop and removes parallax, flicker and moving pulses. Hidden or offscreen instances pause. A lost WebGL context stops drawing and shows a status message; recovery redraws. Reopen or reload after disposing the standalone preview.

## Rendering and measured scope

Three batched line draws and one points draw build 412 core strands, 14 broken orbital bands and roughly 5,700–14,500 outer fragments/sparks across quality modes. Shaders handle dense overlap, jitter, flicker and execution pulses. Two low-resolution blur passes and a premultiplied composite provide controlled additive bloom. Auto starts at Balanced, steps down on sustained slow frames and can recover to Balanced. The render target has a pixel cap. No per-particle CPU animation or media asset is used at runtime.

One standalone Chrome headless run on an **Apple M2, 8 GiB**, using ANGLE Metal, showed the following at a 1080 × 760 viewport and DPR 1. Each tier ran for about five seconds in Online. GPU times are sampled WebGL timer query durations for reactor draws, not whole-system GPU workload. Renderer task time is the Chrome main-thread delta, not total CPU.

| Tier | Frames/s | p95 frame interval | p95 GPU draw | Renderer task ms/s | JS heap |
|---|---:|---:|---:|---:|---:|
| Balanced | 60.0 | 16.7 ms | 0.80 ms | 61.9 | 4.48 MiB |
| High | 60.0 | 16.7 ms | 0.92 ms | 53.0 | 5.17 MiB |
| Low | 60.0 | 16.8 ms | 0.64 ms | 52.1 | 4.34 MiB |

Swap stayed at 427 MiB; reported free memory went from 48% to 47% over the wider browser and capture run. These are host-wide observations, not per-process peak unified memory. The short measurement does not establish sustained native 60 FPS, thermal behavior or impact on STT and synthesis.

Browser verification used byte-matched copies of the two pinned CDN modules, a disposable profile and loopback HTML. It checked all states, audio clamp and response, quality resize, system and preview reduced motion, lost-context recovery, hidden shutdown, keyboard focus, a 390 px viewport, and transparent output (zero background alpha, nonzero core alpha). The review screenshot and 8.47-second clip are browser captures, not native screenshots or real voice evidence.

## Native gate (not implemented)

After approval, use pinned locally bundled Three.js and feed the renderer from `frontend/src/components/reactor/reactor-state.ts` and the existing trusted voice envelopes. The native state resolver remains authoritative: actual microphone capture or playback start must precede the corresponding activity. Use the existing reactor as fallback, preserve shutdown and reduced motion, and compare paired reactor-on/off runs for frame times, CPU/GPU load, host pressure, native STT and authorized Jarvis2 synthesis on the M2. Verify shutdown and packaged behavior before considering replacement. Do not build another numbered product candidate or replace the installed application for this preview.
