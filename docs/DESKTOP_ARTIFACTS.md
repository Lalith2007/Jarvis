# macOS desktop artifacts

Use `frontend/release/product-candidate3/` for the fixture-free product candidate. `frontend/dist/` holds Vite assets only. Keep the controlled acceptance lanes (`frontend/release/packaged/` and `frontend/release/acceptance/`) separate from the product candidate and from `/Applications/J.A.R.V.I.S.app`.

Build in isolated source with a reviewed arm64 Python closure staged at `frontend/native-resources/backend/`. `npm run native:package` builds the wake helper from Swift source, builds the renderer, and emits a directory package. Before packing and after emitting the bundle, compare the entire staged `backend/app/` tree, backend entry points, and backend README with the tested source. Missing, extra, changed, and linked sources fail the check. Do not bundle `.env`, approval records, private profiles, logs, weights, or user data. Check the seal with `codesign --verify --deep --strict`. Keep one relevant verified rollback before replacing the candidate; don't create another numbered slot. The two superseded product candidates were removed from the build directory.

## Verified scope

- A fixture-free native candidate opened through LaunchServices, authenticated to its owned backend, rejected unauthenticated readiness, reused its instance on reopen, and released the listener on normal AppKit quit. This was not a physical Cmd+Q test or notarization proof.
- Native UI verified scoped repository search, honest unavailable status without hosted authorization, owned process diagnostics, and reduced motion without losing state labels. A synthetic README containing another command rendered only as evidence; it did not cause an additional read or model call.
- Playwright 1.61.0 uses headless-shell revision 1228 (`149.0.7827.55`). Provision explicitly in an isolated `PLAYWRIGHT_BROWSERS_PATH` with the locked interpreter's `-B -m playwright install --only-shell chromium`. The driver rejects mismatched browser versions. Exact-revision loopback tests verified navigation, extraction, cookie isolation, closed-context denial, and shutdown. No startup download or production browser grant was verified.

The native hosted broker and ordinary-context Scope B are not active. The voice acceptance lane is separate; see [Sprint 19 voice evidence](SPRINT19_VOICE_ACCEPTANCE.md). Do not install, register at login, deploy, or replace the installed application from this checkpoint.
