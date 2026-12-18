# Bulkhead GUI Release Build & Teardown Hygiene

Date: 2026-12-18. Host: Manjaro Linux (`x86_64`), `/usr/bin/node` v26.13.1 + `npm` 12.2.2 (`PATH=/usr/bin:$PATH`), `rustc`/`cargo` 1.100, `webkit2gtk-4.1` 2.54.2.

## 1. Frontend Vite Build (`npm run build`) — VERIFIED

- Log: [`../logs/ui-release-vite.log`](../logs/ui-release-vite.log)
- `vite v5.4.21` built `dist/index.html` (`1.12 kB`) and `dist/assets/index-D4438UUP.js` (`14.11 kB`) in `112ms`.

## 2. Tauri Release Build (`npm run tauri build`) — VERIFIED

- Logs:
  - [`../logs/tauri-release-build.log`](../logs/tauri-release-build.log) (`deb` + `rpm` + release binary; AppImage failed inside offline sandbox on `AppRun-x86_64` DNS lookup)
  - [`../logs/tauri-release-appimage.log`](../logs/tauri-release-appimage.log) (`--bundles appimage` with network access for `AppRun-x86_64` + `linuxdeploy`)
- Produced artifacts (gitignored under `ui/src-tauri/target/`):
  - Binary: `ui/src-tauri/target/release/bulkhead-ui` (`12M`)
  - Deb: `ui/src-tauri/target/release/bundle/deb/Bulkhead_0.1.0_amd64.deb` (`3.0M`)
  - RPM: `ui/src-tauri/target/release/bundle/rpm/Bulkhead-0.1.0-1.x86_64.rpm` (`3.0M`)
  - AppImage: `ui/src-tauri/target/release/bundle/appimage/Bulkhead_0.1.0_amd64.AppImage` (`104M`)

## 3. Dev Teardown Hygiene — VERIFIED

- `ui/src-tauri/src/main.rs` calls `sidecar.kill_child()` on `RunEvent::ExitRequested`, and `python3 -m bulkhead rpc` exits on stdin EOF.
- Bracket-safe process check (`pgrep -af '[t]arget/debug/bulkhead-ui|[W]ebKit|[b]ulkhead rpc|[q]emu-system'`) confirmed `NO_ORPHANS` (see also [`../logs/gui-teardown.log`](../logs/gui-teardown.log)).
