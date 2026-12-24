# macOS desktop artifacts

Use `frontend/release/product-candidate3/` for the fixture-free product candidate. `frontend/dist/` holds Vite assets only. Keep the controlled acceptance lanes (`frontend/release/packaged/` and `frontend/release/acceptance/`) separate from the product candidate and from `/Applications/J.A.R.V.I.S.app`.

Build in isolated source with a reviewed arm64 Python closure staged at `frontend/native-resources/backend/`. `npm run native:package` builds the wake helper from Swift source, builds the renderer, and emits a directory package. Before packing and after emitting the bundle, compare the entire staged `backend/app/` tree, backend entry points, and backend README with the tested source. Missing, extra, changed, and linked sources fail the check. Do not bundle `.env`, approval records, private profiles, logs, weights, or user data. Check the seal with `codesign --verify --deep --strict`. Keep one relevant verified rollback before replacing the candidate; don't create another numbered slot. The two superseded product candidates were removed from the build directory.

## Paired candidate (2026-12-24)

Keep `mac-arm64/J.A.R.V.I.S.app` and its private sibling `HostedBroker/` together inside candidate 3. The prior strictly verified package was retained as `rollback.bundle`. The final fixture-free stage reached readiness on three launches, ran ordinary Chat search over README and LICENSE, and ran the real broker and sealed Python qualification graph up to a deliberately denied dispatch. Settings revocation and AppKit quit while checking reaped the owned broker. All three exits were zero and released port 18080. A prior startup timeout remains unexplained. This checks local readiness only, not real Keychain access, approved dispatch or physical Cmd+Q. Public source omits the private evidence pins.

## Verified scope

- A fixture-free native candidate opened through LaunchServices, authenticated to its owned backend, rejected unauthenticated readiness, reused its instance on reopen, and released the listener on normal AppKit quit. This was not a physical Cmd+Q test or notarization proof.
- Native UI verified scoped repository search, honest unavailable status without hosted authorization, owned process diagnostics, and reduced motion without losing state labels. A synthetic README containing another command rendered only as evidence; it did not cause an additional read or model call.
- Playwright 1.61.0 uses headless-shell revision 1228 (`149.0.7827.55`). Provision explicitly in an isolated `PLAYWRIGHT_BROWSERS_PATH` with the locked interpreter's `-B -m playwright install --only-shell chromium`. The driver rejects mismatched browser versions. Exact-revision loopback tests verified navigation, extraction, cookie isolation, closed-context denial, and shutdown. No startup download or production browser grant was verified.

A disposable, strictly sealed `ai.jarvis.sprint19.hosted-test` copy verified Settings authorization and deliberately typed input, contextual mock follow-up, grant isolation, interruption, incomplete output, broker death, expiry, revocation and owned process/port cleanup on AppKit quit. The full embedded backend matched the isolated source. The mock transport worker did not inherit a synthetic credential from the launcher. No live provider, Keychain, protected voice or private workspace data was used. This is not a fixture-free live admission or physical Cmd+Q result. The product candidate was left unchanged and ordinary-context Scope B is off.

The voice acceptance lane is separate; see [Sprint 19 voice evidence](SPRINT19_VOICE_ACCEPTANCE.md). Do not install, register at login, deploy, or replace the installed application from this checkpoint.
