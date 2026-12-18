# Bulkhead

> Watertight compartments for Android apps and projects.

A host-side, Docker-like manager for isolated Android workspaces and containers. A **workspace** is an emulator (an `re` rooted research AVD, or an unrooted `personal` Play AVD). A **container** is a secondary Android user inside a workspace: one per project, with several apps each, separate accounts/data/UIDs, and an optional per-container network profile.

Bulkhead orchestrates **native Android isolation** over `adb` — it does not write a sandbox engine and does not depend on Magisk for profile/user isolation. One Python stdlib-only core powers the CLI and (later) a Tauri GUI.

- **Status:** Phase 0 — feasibility spike. Approved plan: `~/.commandcode/plans/bulkhead-android-sandbox.md`.
- **Runs on the PC host only.** The emulator is never run as root/sudo.
- **Legitimate use:** own devices/apps/accounts, or targets you are explicitly authorized to test. No bypass of app/server controls, no automatic account creation, no modified or pirated APKs.

## Layout

| Path | Purpose |
| --- | --- |
| `bulkhead/` | Python core + CLI (`cli.py`, `rpc.py`, `core/`), stdlib only |
| `config/bulkhead.example.json` | Declarative workspaces, containers, images, network profiles |
| `scripts/` | AVD creation + Phase 0 spike scripts |
| `verify/` | Gate checks (users, packages, data dirs, network, resources) |
| `tests/` | stdlib `unittest` parser tests over `tests/fixtures/` |
| `ui/` | Tauri 2 + Vite vanilla-JS GUI (later phase) |
| `docs/` | `phase0-findings.md`, manual steps, isolation/network/RPC notes |
| `logs/` | Command/output logs (real output only; no faked gates) |

## Quickstart (WIP — Phase 1 CLI)

```sh
# SDK/JDK from the wa-lab setup
source ~/android-lab/env.sh

# Phase 0 feasibility spike (boots wa-lab, verifies multi-user + network primitives)
./scripts/00_spike_verify.sh        # output -> logs/spike.log ; findings -> docs/phase0-findings.md

# CLI (Phase 1+)
python3 -m bulkhead doctor
python3 -m bulkhead ws list
python3 -m bulkhead create re-lab/demo --image re-basic
python3 -m bulkhead run re-lab/demo com.android.settings
# (or `pip install -e .` once, then use the `bulkhead` console script from anywhere)
```

## Isolation model and limits

Secondary users / managed profiles separate app data, accounts, UIDs and SELinux domains. **Inside a rooted workspace, root sees every container** — the AVD/workspace is the real security boundary; anything that must be genuinely separate from RE tooling goes in a different (unrooted personal) AVD. User/profile isolation is not root-hiding and does not defeat anti-tamper or Play Integrity; the Magisk/Zygisk/DenyList stack is a separate, manual research-lab concern (see `~/android-lab/README.md` §7), not part of Bulkhead.
