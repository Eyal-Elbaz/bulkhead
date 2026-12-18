# Bulkhead

> Watertight compartments for Android apps and projects.

A host-side, Docker-like manager for isolated Android workspaces and containers. A **workspace** is an emulator (an `re` rooted research AVD, or an unrooted `personal` Play AVD). A **container** is a secondary Android user inside a workspace: one per project, with several apps each, separate accounts/data/UIDs, and an optional per-container network profile.

Bulkhead orchestrates **native Android isolation** over `adb` — it does not write a sandbox engine and does not depend on Magisk for profile/user isolation. One Python stdlib-only core powers the CLI and (later) a Tauri GUI.

- **Status:** v0.1.0 — Core CLI, `bulkhead.pyz` zipapp, fail-closed network engine, Tauri 2 + Vite GUI (release `.deb`/`.rpm`/`.AppImage`), `wa-lab` (rooted userdebug) & `bh-personal` (unrooted Play) AVDs.
- **Runs on the PC host only.** The emulator is never run as root/sudo.
- **Legitimate use:** own devices/apps/accounts, or targets you are explicitly authorized to test. No bypass of app/server controls, no automatic account creation, no modified or pirated APKs.

## Layout

| Path | Purpose |
| --- | --- |
| `bulkhead/` | Python core + CLI (`cli.py`, `rpc.py`, `core/`), stdlib only |
| `config/bulkhead.example.json` | Declarative workspaces, containers, images, network profiles |
| `scripts/` | AVD creation + Phase 0 spike scripts + `build_pyz.sh` |
| `verify/` | Gate checks (users, packages, data dirs, network, resources) |
| `tests/` | stdlib `unittest` parser/lifecycle tests over `tests/fixtures/` (`11/11` passing) |
| `ui/` | Tauri 2 + Vite vanilla-JS offline GUI (`bulkhead-ui`, `.deb`, `.rpm`, `.AppImage`) |
| `docs/` | Findings, verification records, and manual runbooks |
| `logs/` | Command/output logs (real output only; no faked gates) |

## Quickstart

```sh
# SDK/JDK from the wa-lab setup
source ~/android-lab/env.sh

# CLI (source or zipapp)
python3 -m bulkhead doctor
python3 dist/bulkhead.pyz doctor
python3 -m bulkhead ws list
python3 -m bulkhead create demo --net offline
python3 -m bulkhead net reconcile
python3 -m bulkhead run demo com.android.settings

# GUI (release or dev; ensure /usr/bin is first on PATH for Node v26)
export PATH=/usr/bin:$PATH
cd ui && npm run tauri dev
```

## Verification Matrix

| Component / Gate | Status | Notes & Evidence |
| --- | --- | --- |
| Python core + CLI + `bulkhead rpc` + `dist/bulkhead.pyz` | **VERIFIED** | `11/11` unit tests ([`logs/final-unittest.log`](logs/final-unittest.log)), `bulkhead.pyz` (`61K`) `--version`/`doctor` ([`logs/final-pyz.log`](logs/final-pyz.log)) |
| Per-container network (`offline` REJECT + fail-closed + `net reconcile`) | **VERIFIED** | [`docs/net-verify.md`](docs/net-verify.md), [`docs/fail-closed.md`](docs/fail-closed.md) |
| `stop`/`rm` race hardening + snapshot save/load (`bh-p2`) | **VERIFIED** | [`docs/snapshot-and-hardening.md`](docs/snapshot-and-hardening.md) |
| Tauri 2 + Vite GUI release build (`.deb`/`.rpm`/`.AppImage`) + teardown hygiene | **VERIFIED** | [`docs/gui-release.md`](docs/gui-release.md) |
| Proxy / TLS interception spike (per-UID DNAT + Conscrypt APEX `nsenter`) | **VERIFIED (primitives)** | [`docs/proxy-tls-spike.md`](docs/proxy-tls-spike.md); `proxy`/`burp`/`mitmproxy` profiles remain refused until host proxy + CA are integrated |
| Personal Play AVD (`bh-personal`, `google_apis_playstore`) | **VERIFIED (AVD/CLI)** | `adb root` refused, `pm create-user` allowed; Play sign-in is manual ([`docs/personal-play-avd.md`](docs/personal-play-avd.md)) |
| `wa-lab` Magisk hiding stack (Zygisk/LSPosed/Shamiko/PIF/TrickyStore/HMA/Play Integrity) | **MANUAL / BLOCKED-EXTERNAL** | Requires on-device GUI + account sign-in; exact runbook in [`docs/magisk-hiding-stack.md`](docs/magisk-hiding-stack.md) |
| Work profile / DPC backend (TestDPC / Shelter) | **DEFERRED** | Secondary users + separate RE/personal AVDs cover v1 isolation |

## Isolation model and limits

Secondary users / managed profiles separate app data, accounts, UIDs and SELinux domains. **Inside a rooted workspace, root sees every container** — the AVD/workspace is the real security boundary; anything that must be genuinely separate from RE tooling goes in a different (unrooted personal) AVD. User/profile isolation is not root-hiding and does not defeat anti-tamper or Play Integrity; the Magisk/Zygisk/DenyList stack is a separate, manual research-lab concern (see `~/android-lab/README.md` §7), not part of Bulkhead.
