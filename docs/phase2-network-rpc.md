# Bulkhead Phase 2 addendum — rpc sidecar e2e + live network capability

Date: 2026-12-18. AVD `wa-lab`, `system-images;android-35;google_apis;x86_64`, userdebug, `adb root` → `uid=0 … context=u:r:su:s0`. Emulator booted normal headless (`-no-window -no-snapshot`, **no** `-writable-system`); all firewall state is runtime-only and was removed before power-down. Raw log: `../logs/phase2-device.log`; rpc transcript: `../logs/rpc-device.jsonl`.

## A) `bulkhead rpc` JSON-lines — device lifecycle VERIFIED

The Tauri sidecar protocol (newline-delimited JSON on stdin/stdout; logs on stderr) was exercised against the live emulator. Every request returned a well-formed response with no stderr errors:

| id | method | Result (key fields) |
| --- | --- | --- |
| 1 | `ps` | `emulator-5554 device`, users `[{id:0,name:Owner,running:true,kind:owner}]` |
| 2 | `create` `{target:"rpcdemo"}` | `Success: created user id 10`, `user=bh-rpcdemo`, `ok=true` |
| 3 | `run` `{target:"rpcdemo", package:"com.android.settings"}` | `ok=true`, `method=am-launcher-intent`, `foreground_user="10"`, `Starting: Intent … pkg=com.android.settings` |
| 4 | `stop` `{target:"rpcdemo"}` | `rc=0`, `switched_to_owner=true` (foreground moved 10→0 before `am stop-user`; no "Can't stop current user") |
| 5 | `rm` `{target:"rpcdemo"}` | `Success: removed user`, `ok=true` |
| 6 | `ps` | back to only `Owner` (id 0) |

This closes the gap noted after the CLI smoke: the device-mutating rpc methods (`ps/create/run/stop/rm`) route to the same handlers the CLI uses and are now verified over JSONL, not only over argparse. Read-only rpc methods (`doctor`, `ws.list`, `net.plan`) and the no-device JSON-RPC error path were verified offline in `logs/phase2-offline.log`.

## B) Per-container network enforcement — runtime owner rules VERIFIED installable/persistent (short window)

The Phase 0 findings listed `xt_owner`/netd-flush as unverified. The live probe on android-35/wa-lab was positive for the filter-table owner-match mechanism:

- Binaries: `/system/bin/iptables` and `/system/bin/ip6tables`, **v1.8.10 (legacy)**.
- `OUTPUT` chain exists with Android vendor/firewall hooks `oem_out`, `fw_OUTPUT`, `st_OUTPUT`, `bw_OUTPUT` (v4 and v6); default policy `ACCEPT`.
- Capability probe (synthetic UID range `1099900-1099999`, **not** an assigned user — module/install test only):
  ```
  iptables -N bh_out
  iptables -C OUTPUT -j bh_out 2>/dev/null || iptables -I OUTPUT -j bh_out
  iptables -A bh_out -m owner --uid-owner 1099900-1099999 -j REJECT
  # rule_rc=0
  iptables -S bh_out
  #   -N bh_out
  #   -A bh_out -m owner --uid-owner 1099900-1099999 -j REJECT --reject-with icmp-port-unreachable
  iptables -S OUTPUT | grep bh_out
  #   -A OUTPUT -j bh_out
  ```
- **netd reconciliation check:** after `sleep 8`, the chain, the REJECT rule, and the `OUTPUT` jump were all still present (`-N bh_out`, `-A …REJECT…`, `-A OUTPUT -j bh_out`). Android's firewall/netd did **not** immediately flush a custom `OUTPUT` jump + chain on this userdebug image.
- Cleanup (also discarded entirely by powering off the `-no-snapshot` AVD):
  ```
  iptables -D OUTPUT -j bh_out; iptables -F bh_out; iptables -X bh_out
  # cleanup_done ; bh_out_removed
  ```

Real container UID ranges come from `network.user_app_uid_range(uid)` / `isolated_uid_range(uid)` (e.g. Android user 10 → app `1010000-1019999`, isolated/zygote `1090000-1099999`; observed GMS `1010143`). `bulkhead net plan --uid <androidUserId> --profile offline|direct|proxy` generates the exact v4+v6 commands offline; `net apply/status` run them on a rooted workspace.

### What this does NOT prove (do not overclaim)

- **Functional per-app traffic block was not headless-asserted.** The owner module matches app-UID traffic; root (`uid 0`), shell (`2000`) and system UIDs bypass `--uid-owner`, so `ping`/`curl` from `adb shell` cannot validate the rule. A real check needs an app process in the container generating traffic plus counters/connectivity assertions (a `net verify` step).
- **No reboot/snapshot persistence test.** Rules are runtime kernel state; the AVD was cold-booted `-no-snapshot` and then powered down. Netd may reconcile/flush on other builds, firewall reload, or reboot; re-apply after boot (`bulkhead net apply`) is the intended model.
- **Proxy/DNAT/TLS interception still untested:** per-UID DNAT/transparent redirect to a host proxy (`10.0.2.2:<port>`), Burp invisible-proxy / mitmproxy modes, per-user VPN fallback, and system CA injection (android-35 conscrypt APEX `/apex/com.android.conscrypt/cacerts`) are separate Phase 2 items. Workspace-wide `-http-proxy` is an emulator flag (AVD restart), not a live per-container switch.
- `ip6tables` binary exists (v1.8.10) but v6 rule install was not separately exercised; `network.plan` emits both v4 and v6 commands.
- Not a security boundary against a rooted/compromised workspace: root can read other users' data and alter/flush rules. The AVD/workspace remains the real isolation boundary (see README "Guarantees and limits").

## State / cleanup

- `bh_out` chain and `OUTPUT` jump removed; `iptables -S | grep bh_out` empty. Emulator powered down (`adb devices` empty, no residual QEMU/frida). No persistent system/image files were modified by the probe (runtime iptables only; Magisk/rootAVD and frida-server from earlier phases are unchanged).
- `bulkhead net apply` can be promoted from "experimental" to **runtime-supported on `wa-lab` userdebug android-35 for filter-table owner REJECT**, pending the functional `net verify` + reboot-persistence checks; proxy/CA/DNAT remain experimental/manual.
