# Sprint 19: voice verification and acceptance gates

## Integrated controlled build (2026-12-06)

The signed controlled bundle initialized protected Studio and the authenticated backend. Reopening reused the instance, unauthenticated readiness returned `401`, and normal AppKit termination reaped the owned processes and released the port. Separate native UI checks used deterministic **Test mode** intelligence. A software `played` receipt proves stream delivery and playback completion, not what the owner heard. The same-signature owner retry reached the protected 45 s synthesis deadline without a playback receipt. Audibility, follow-up, physical Cmd+Q/relaunch and genuine hosted conversation remain open.

The local STT path uses pinned Whisper Turbo and Silero, explicit English, and unrewritten trimmed text. Synthetic WAV/WebM yielded 8/8 expected utterances and 4/4 empty silence/noise cases; warm speech was 1.17–1.63 s. Acoustic playback-tail rejection and actual speaker accuracy remain unverified. Capture is suppressed during playback and for at least 350 ms afterward. Voice session inactivity can be set to 30, 60, or 120 seconds. Microphone off is immediate and tray session end does not extend consent.

Jarvis2 stays MPS/FP16, 16 steps, guidance 2.0, on-demand retained weights, fresh uncached conditioning, and a 45 s cooperative deadline. The protected supervisor watches the owned worker and revokes interrupted voice sessions before rebinding. A replacement never replays the failed request. No real enrollment or Keychain change is part of this checkpoint. Keep audio, transcripts, private configuration, and diagnostic records out of source control. Never work around normal macOS permission prompts.

## Fresh synthetic conditioning (2026-12-18)

`--synthetic-reference` uses a synthetic mono PCM16 24 kHz reference (“This is a synthetic sample for the local audio test.”). With a fresh reference encode per turn, matching NumPy Gumbel draws (1931), identical checkpoints, guidance 2.0 and 16 steps, all six normalized English checks passed. On M2/8 GiB, MLX reached PCM in 5.32 / 7.16 / 5.21 s and MPS in 10.67 / 16.79 / 7.81 s for 43 / 231 / 43 target positions. Separate cold loads were 6.86 / 5.09 s. One sequence each; sandbox denied MPS graph cache writes. Continue controlled MLX comparisons, not a production migration. No owner conditioning, playback or quality acceptance.
### Jarvis2 source-mapping experiment (2026-12-29)

19-S3 experiment only: release the FP32 safetensors source mapping after each independently materialized FP16 transformer block instead of holding the whole mapping open. Four separate network-denied processes converted the same first four pinned layers in bounded/shared/shared/bounded order. Process peak RSS was 109.3 / 289.4 / 289.4 / 109.4 MiB; FP16 byte digest prefixes agreed. Times were 0.640 / 0.075 / 0.075 / 0.078 s; do not compare cold and warm file-cache timings as inference latency. System swap used stayed at 1,138.44 MiB. This isolates the conversion loop, not retained MLX allocations or total system memory. The follow-up including actual MLX block construction stopped on system pressure warning before the first measurement. No synthesis, acoustic parity or production migration is claimed.

### Active inference protection and load investigation (2026-12-29)

19-S3: the sandboxed API worker already reports inference boundaries to an independent supervisor. During an active STT or TTS job the supervisor now polls the same Darwin pressure reader at most 250 ms apart under normal scheduling. Critical or unknown pressure kills and reaps only the worker's private process group, checks the socket identity before unlinking, and exits 75 without replacement or replay. Electron retires voice and reports the memory fault; text remains separate. Synthetic active-job tests used real sleeping processes and injected pressure, not protected speech or forced system pressure.

The checkpoint has about 1,680 MiB of FP32 transformer layers (about 840 MiB retained as FP16), 592.5 MiB of text embeddings read by selected rows, and a separate 768 MiB FP32 codec including about 360 MiB semantic model and 196 MiB acoustic encoder. File sizes, allocator counters, system swap and RSS must not be summed. The experimental probe materializes seven layers at a time and finishes conditional logits before building the unconditional graph. It logs phase-level RSS high water and MLX active/cache/peak bytes. A network-denied synthetic attempt stopped at the more conservative **warning** threshold after 7.13 s during loading, before backbone completion, codec load or Whisper. Sampled RSS reached 1,035,200 KiB; swap used remained 1,298.44 MiB and the swap-out counter did not advance. No comparison of activation peaks, synthesis latency or PCM parity was possible. Do not promote this experiment or repeat under the same conditions.

### Memory-pressure stop and interruption (2026-12-28)

Two network-denied four-thread probes started at Darwin pressure 1 and stopped at level 4 before the first complete short turn. The first cold load took 7.48 s; at 20.68 s system swap used had grown from 4,573 to 6,079 MiB. The second started at 1,075 MiB used. It loaded in 6.463 s and stopped at 18.42 s with 2,211 MiB used. VM counters in that window: 0.81 MiB swapped in, 1,134.5 MiB out system-wide, not attributable to one process. The second comparison scheduled release/retain/retain/release of Whisper between turns, but never reached STT. It establishes neither a winner nor a causal explanation. No warm, sustained, peak process RSS, playback or reload result. Do not migrate.

The probe now records the time to one in-memory PCM16 WAV, not an audible start. Iterative masks change across the whole utterance and the current renderer decodes a complete WAV. Intermediate denoising output is not a stable audio prefix. The governed sidecar now rejects new work at critical or unknown pressure before admission; this does not stop an already admitted job. No changes to production weights or sampling.

Escape interrupts scoped playback immediately and a stale ended event cannot acknowledge success. The microphone tail guard stays in place. Unverified wake no longer reads the private mission count or passes speaker names or confidence into the prompt. A sample alone cannot enable owner delivery. No acoustic barge-in, verified owner phrase, enrollment or full duplex is claimed.

### MLX terminal mask and CPU codec experiment (2026-12-23)

Hypotheses: skip ranking when all remaining positions must win, stop once no masks remain, and test whether four Torch CPU threads shorten the shared Higgs codec path. Three separate network-denied runs, identical fresh synthetic conditioning, noise sequence, 16-step schedule, FP16 backbone, guidance 2.0 and pinned Whisper. Times in seconds for short / long / short; per-turn time excludes cold load.

| Lane | Start through PCM | Including re-encode and English ASR |
| --- | --- | --- |
| Previous MLX, two threads | 5.080 / 7.942 / 3.008 | 10.412 / 13.985 / 5.305 |
| Terminal mask shortcut, two threads | 4.927 / 7.655 / 3.684 | 8.259 / 13.995 / 5.298 |
| Shortcut, `--codec-threads 4` | 3.607 / 6.681 / 2.622 | 7.626 / 10.139 / 4.078 |

Corresponding final code arrays and decoded PCM matched byte-for-byte by SHA-256 across all three MLX runs. All nine normalized word checks passed. The shortcut alone was mixed. Four threads merit a counterbalanced pressure test, not a production switch: one ordered sequence each, system swap used increased from 3,338 to 6,312 MiB, MLX peak about 3.05 GB in each process. No attribution of system swap to a single process. This is not MPS parity, owner conditioning, sustained residency, audible quality or duplex evidence. Jarvis2 stays on its existing production path.


## Pinned OmniVoice MLX comparison (2026-12-11)

`scripts/omnivoice-mlx-backbone.py` and `scripts/omnivoice-mlx-sampler.py` provide bounded offline prototypes. The exact FP32 28-layer backbone comparison produced 32/32 matching top token IDs across eight codebooks and a maximum logit difference of 0.00018311. Shared pinned Torch Higgs decoding produced identical finite PCM in that forward-pass test. This was not iterative or cloned audio equivalence.

The subsequent resident MLX experiment completed the full 16-step schedule with the same pinned OmniVoice checkpoint, guidance 2.0, text tokenizer and shared Torch Higgs codec. The two FP16 lanes used separate fixed random draws. Pinned Whisper Turbo recovered the expected English words in all six synthetic, reference-free samples after punctuation/case normalization.

| Generation to PCM | First short | Long | Next short |
|---|---:|---:|---:|
| MLX | 1.29 s | 4.96 s | 1.46 s |
| Stock MPS | 2.63 s | 9.02 s | 2.93 s |

Swap rose by roughly 1.1 GiB. Process RSS, MLX allocator counters, and MPS driver allocations are not additive. The prototype bypassed Jarvis2 reference conditioning, the protected Studio lease, microphone and native delivery. Do not promote it to production based on these measurements. A next comparison needs matched synthetic reference conditioning, shared sampling draws, stable pressure and an independent quality check. For a fresh run use `scripts/voice-baseline.py` and stop rather than compare lanes under worsening pressure.
