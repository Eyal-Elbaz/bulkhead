---
name: bulkhead-lab-ops
description: Step-by-step skill for driving the Bulkhead Android lab and its JSON-lines rpc/CLI from an AI harness or shell.
version: 0.1.0
---

# Bulkhead lab operations skill

Use this when an agent/harness needs to operate Bulkhead without the Tauri GUI — over the CLI, the
`bulkhead rpc` JSON-lines sidecar, or adb directly. Companion to
[`bulkhead-agent.md`](./bulkhead-agent.md) and the machine-readable
[`bulkhead-tools.json`](./bulkhead-tools.json).

## 0. Environment

```sh
cd ~/Documents/Bulkhead
source ~/android-lab/env.sh            # ANDROID_HOME, JAVA_HOME, platform-tools/emulator on PATH
export PATH=/usr/bin:$PATH            # real Node/npm, not the Bun shim (~/.bun/bin/node)
ADB=~/Android/Sdk/platform-tools/adb
```

Guest root is `adb root` (userdebug `uid=0`, or Magisk `su`). Never `sudo` the host emulator.

## 1. Is a workspace up? Bring one up.

```sh
$ADB devices                                   # emulator-5554  device   (empty list = AVD off)
~/Android/Sdk/emulator/emulator -list-avds     # bh-research, bh-personal
# headless boot (detached):
nohup ~/Android/Sdk/emulator/emulator -avd bh-research -no-window -no-snapshot \
  -no-boot-anim -no-audio > ~/android-lab/artifacts/emulator.log 2>&1 &
$ADB wait-for-device
for i in $(seq 1 40); do [ "$($ADB shell getprop sys.boot_completed | tr -d '\r')" = 1 ] && break; sleep 5; done
$ADB root; sleep 3; $ADB wait-for-device
```

Secondary users persist in the AVD disk; runtime iptables rules do NOT survive a cold reboot —
re-run `net reconcile` / `net apply` after boot.

## 2. JSON-lines rpc (what the Tauri sidecar / harness bridge calls)

Start: `python3 -m bulkhead rpc` (cwd = repo root, `PYTHONPATH=.`). One JSON object per stdin line;
one response per stdout line; logs go to stderr/file, never stdout.

Request:
```json
{"id": 1, "method": "ps", "params": {}}
```
Response:
```json
{"id": 1, "result": {"devices": [ {"serial": "emulator-5554", "state": "device", "users": [ {"id":0,"name":"Owner","running":true,"kind":"owner"} ]} ]}}
```
Error: `{"id":1,"error":{"message":"no online emulator/device; start a workspace with bulkhead ws up <ws>"}}`

Methods/params: see [`bulkhead-tools.json`](./bulkhead-tools.json). CLI equivalent:
`python3 -m bulkhead <cmd> [--json]`, e.g. `bulkhead ps`, `bulkhead ws list`,
`bulkhead create demo --net offline`, `bulkhead run demo com.android.settings`,
`bulkhead add-app demo installed:com.android.chrome`, `bulkhead net verify off --sibling sib`.

## 3. Containers and APK upload

- Container = Android secondary user named `bh-<c>`; the numeric Android user id (`pm list users`)
  is what `pm install-existing --user <id>` and iptables owner UID bands use
  (`userId*100000 + 10000..19999` app, `+90000..99999` isolated/zygote).
- Enable an already-installed package in a container:
  `pm install-existing --user <androidUserId> <pkg>`.
- Upload a host APK: `bulkhead add-app <ws>/<container> /abs/path/app.apk` → `adb install -r`,
  then `pm install-existing` for each newly-added package in the target user. Owner user 0 needs no
  `install-existing`. Only reputable APK sources; log URL/version/sha256.

## 4. Network fail-closed and verification

- Profiles: `direct` (no owner REJECT), `offline` (`bh_out` owner-match REJECT for the user's UID
  bands, v4+v6), `proxy`/`burp`/`mitmproxy` (per-UID redirect + CA — UNVERIFIED interception spike;
  the CLI refuses these until DNAT/CA is proven).
- Confirm before launch: `bulkhead net status <ws>/<c>` / live `iptables -S bh_out` must show the
  jump + owner rule. `bulkhead run` refuses an `offline` container it cannot confirm.
- Prove with real traffic, not root/shell pings (root bypasses owner match):
  `bulkhead net verify off --sibling sib` — monkey+VIEW launch, then
  `iptables -L bh_out -v -x -n` counters; offline REJECT pkts >0 vs sibling RETURN pkts >0.
- After reboot: `bulkhead net reconcile` (idempotent chain+jump+rules from state.json profiles).

## 5. Teardown discipline

- Remove only `bh-*` users created for the current test (`bulkhead rm <c>`); switch to owner 0 and
  wait for `am get-current-user` to leave the target before `am stop-user`/`pm remove-user`
  (switch-user is async — "Can't stop current user" is a timing race; poll then retry).
- Leave named/persistent containers (e.g. `bh-steimatzky`) and any app the operator is using.
- Reap GUI/orphans with bracket-safe self-excluding patterns:
  `pgrep -af '[b]ulkhead rpc'`, `pgrep -af '[q]emu-system'`, `pgrep -af '[t]arget/debug/bulkhead-ui'`;
  kill by PID. Never unbracketed `pkill -f bulkhead-ui` — the pattern matches the calling shell.
- Power the AVD down (`adb emu kill`) only when the session/test is finished; the desktop GUI may
  intentionally keep it running.

## 6. Hard exclusions

No WhatsApp (`com.whatsapp`/`w4b`/Business) install/launch/modify/DenyList/scope; no server/account
bypass; no real personal accounts; no pirated/modified APKs; host emulator never under `sudo`.
External blockers (host sudo password, manual Play/GUI login, native clicks) → exact manual steps
in `logs/` + `docs/`, continue everything else, never fake a gate.
