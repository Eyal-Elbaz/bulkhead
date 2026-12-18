# Bulkhead

![Bulkhead Banner](docs/images/bulkhead-banner.svg)

> **Watertight compartments for Android apps and projects.**

Bulkhead is a host-side, Docker-like manager for isolated Android **workspaces** and **containers**.

- A **workspace** is an Android Emulator instance (a rooted `userdebug` research AVD or an unrooted `google_apis_playstore` personal AVD).
- A **container** is a secondary Android user (`bh-<name>`) inside a workspace, with its own app data (`/data/user/<uid>`), accounts, UID band (`userId * 100000 + 10000..19999`), SELinux context, and optional per-container network policy.

Bulkhead orchestrates **native Android multi-user isolation** over `adb` using a zero-dependency Python stdlib core (`bulkhead/`), a portable zipapp (`dist/bulkhead.pyz`), a JSON-lines RPC sidecar (`bulkhead rpc`), and an offline Tauri 2 + Vite desktop GUI (`ui/`).

---

## Highlights

- **Zero-dependency Python core:** Pure Python 3.11+ stdlib CLI, JSON-lines RPC server, and single-file `bulkhead.pyz` zipapp.
- **Fail-closed per-container networking:** Enforces `offline` via root `iptables`/`ip6tables` `--uid-owner` `REJECT` rules in a dedicated `bh_out` chain (`OUTPUT -j bh_out`). Refuses to launch an `offline` container if live rules are missing after cold boot; `bulkhead net reconcile` / `ws up` restores them idempotently.
- **Race-hardened container lifecycle:** Polls `am get-current-user` when switching foreground back to `Owner (0)` and retries transient `am stop-user` / `pm remove-user` races.
- **Offline Tauri 2 + Vite GUI:** Supervised `python3 -m bulkhead rpc` sidecar with minimal capabilities (no shell/fs/process plugins), live workspace/RAM overview, container tree, log stream, and `doctor` diagnostics.
- **Snapshot-aware:** Verified across both cold reboot and `avd snapshot save/load`.

---

## Architecture & Layout

![Bulkhead Architecture](docs/images/bulkhead-architecture.svg)

| Path | Purpose |
| --- | --- |
| `bulkhead/` | Python stdlib core (`cli.py`, `rpc.py`, `core/`) |
| `config/bulkhead.example.json` | Example declarative workspace/container/network config |
| `scripts/` | AVD spike verification (`00_spike_verify.sh`) & zipapp builder (`build_pyz.sh`) |
| `tests/` | Stdlib `unittest` suite (`11/11` passing) over real captured `adb` fixtures |
| `ui/` | Tauri 2 + Vite vanilla-JS desktop GUI (`bulkhead-ui`) |
| `docs/` | Verification records, network/snapshot/proxy findings, and manual runbooks |
| `logs/` | Local command logs (gitignored; only `.gitkeep` tracked) |

---

## Quickstart

### 1. CLI & Zipapp

```sh
# Ensure Android SDK (adb, emulator) is on PATH
python3 -m bulkhead doctor
python3 -m bulkhead ws list

# Create and launch an offline container
python3 -m bulkhead create demo --net offline
python3 -m bulkhead net reconcile
python3 -m bulkhead run demo com.android.settings

# Stop and remove cleanly
python3 -m bulkhead stop demo
python3 -m bulkhead rm demo
```

Build the standalone zipapp:

```sh
./scripts/build_pyz.sh
python3 dist/bulkhead.pyz --version
python3 dist/bulkhead.pyz doctor
```

### 2. Desktop GUI (Tauri 2 + Vite)

```sh
cd ui
npm install
npm run tauri dev      # development window
npm run tauri build    # release binary + .deb / .rpm / .AppImage
```

### 3. Tests

```sh
python3 -m unittest discover -s tests
```

---

## Verification Matrix

| Component / Gate | Status | Notes & Evidence |
| --- | --- | --- |
| Python core + CLI + `bulkhead rpc` + `dist/bulkhead.pyz` | **VERIFIED** | `11/11` unit tests ([`tests/test_parsers.py`](tests/test_parsers.py)); `bulkhead.pyz` (`--version`, `doctor`) |
| Per-container network (`offline` REJECT + fail-closed + `net reconcile`) | **VERIFIED** | [`docs/net-verify.md`](docs/net-verify.md), [`docs/fail-closed.md`](docs/fail-closed.md) |
| `stop`/`rm` race hardening + snapshot save/load | **VERIFIED** | [`docs/snapshot-and-hardening.md`](docs/snapshot-and-hardening.md) |
| Tauri 2 + Vite GUI release build (`.deb`/`.rpm`/`.AppImage`) + teardown hygiene | **VERIFIED** | [`docs/gui-release.md`](docs/gui-release.md) |
| Proxy / TLS interception spike (per-UID DNAT + Android 35 Conscrypt APEX `nsenter`) | **VERIFIED (primitives)** | [`docs/proxy-tls-spike.md`](docs/proxy-tls-spike.md); `proxy`/`burp`/`mitmproxy` profiles remain refused until host proxy + CA are integrated |
| Personal Play AVD (`bh-personal`, `google_apis_playstore`) | **VERIFIED (AVD/CLI)** | `adb root` refused, `pm create-user` allowed; Play sign-in is manual ([`docs/personal-play-avd.md`](docs/personal-play-avd.md)) |
| Rooted AVD Magisk hiding stack (Zygisk/LSPosed/Shamiko/PIF/TrickyStore/HMA) | **MANUAL** | Requires on-device GUI + account sign-in; runbook in [`docs/magisk-hiding-stack.md`](docs/magisk-hiding-stack.md) |
| Work profile / DPC backend | **DEFERRED** | Secondary users + separate AVDs cover v1 isolation |

---

## Isolation Model & Limits

- Secondary users isolate app data, accounts, UIDs, and SELinux domains.
- **Rooted workspace boundary:** Inside a rooted `userdebug` workspace, `root` can inspect all containers and flush `iptables`. The **AVD/workspace** is the security boundary — keep personal accounts in a separate unrooted Play AVD.
- **Host safety:** The emulator is never run as root/`sudo`.
- **Legitimate use only:** Use only on your own devices/apps/accounts or authorized targets. No bypassing app/server controls, no automated account creation, and no modified/pirated APKs.

---

## License

See [LICENSE](LICENSE).
