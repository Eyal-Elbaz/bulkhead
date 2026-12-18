# Bulkhead `net verify` — per-container offline block + sibling allow

Date: 2026-12-18. AVD `wa-lab`, `system-images;android-35;google_apis;x86_64`, userdebug, `adb root` (`uid=0 … context=u:r:su:s0`). Raw log: [`../logs/net-verify.log`](../logs/net-verify.log). Reproducible script: [`../scripts/00_spike_verify.sh`](../scripts/00_spike_verify.sh) (user primitives); the verify engine is `bulkhead/core/network.py::verify`, CLI `bulkhead net verify`.

## Command

```sh
source ~/android-lab/env.sh
python3 -m bulkhead net verify off --sibling sib
# ad-hoc targets resolve to secondary users bh-off=10, bh-sib=11 on emulator-5554
```

Android secondary-user id → app UID band is `userId*100000 + appId`:

| Container | Android user | app UID range | isolated/zygote range |
| --- | --- | --- | --- |
| `bh-off` (offline profile) | 10 | `1010000-1019999` | `1090000-1099999` |
| `bh-sib` (direct/RETURN control) | 11 | `1110000-1119999` | `1190000-1199999` |

## Result — VERIFIED (real packet/byte counters, exit 0)

```
bulkhead net verify  off=user 10 (1010000-1019999)  sibling=user 11 (1110000-1119999)
  offline REJECT app-UID packets: 34  ->  BLOCKED
  sibling RETURN app-UID packets: 7   ->  ALLOWED (no reject rule for sibling)

iptables -L bh_out -v -x -n:
Chain bh_out (1 references)
    pkts      bytes target     prot opt in     out     source               destination
      34     3570 REJECT     all  --  *      *       0.0.0.0/0            0.0.0.0/0            owner UID match 1010000-1019999 reject-with icmp-port-unreachable
       0        0 REJECT     all  --  *      *       0.0.0.0/0            0.0.0.0/0            owner UID match 1090000-1099999 reject-with icmp-port-unreachable
       7     5292 RETURN     all  --  *      *       0.0.0.0/0            0.0.0.0/0            owner UID match 1110000-1119999
       0        0 RETURN     all  --  *      *       0.0.0.0/0            0.0.0.0/0            owner UID match 1190000-1199999
```

- **Offline container blocked:** real app-UID traffic in user 10 (launched via monkey + a Chrome `VIEW https://example.com/` intent + Settings fallback) traversed `OUTPUT → bh_out` and matched the `1010000-1019999` owner `REJECT` rule — 34 packets / 3570 bytes. The isolated/zygote band stayed at 0; traffic was in the main app/GMS UID.
- **Sibling container still has network:** user 11 has **no** REJECT rule; its app traffic matched the `1110000-1119999` `RETURN` accounting rule (7 packets / 5292 bytes) and returned to `OUTPUT` (policy `ACCEPT`, Android `oem_out/fw_OUTPUT/st_OUTPUT/bw_OUTPUT` hooks). `RETURN` is the implicit end-of-custom-chain behavior, so the sibling is allowed while the offline user is refused.

## Method notes / honest limits

- **Why not `su <appuid> nc/ping`:** the on-device `/system/xbin/su` is the AOSP debug su with `su <uid> <cmd…>` semantics — `su 1010143 1010143 3003` failed with `su: failed to exec 1010143: Permission denied`, and it does not establish the app's `inet` supplementary groups. Magisk su (`/debug_ramdisk/su`) denies ADB shell by default. The reliable real-app-UID generator is launching an installed app in the secondary user (`am start-user` + `pm install-existing` + `am switch-user` + `monkey`, plus a cold `am force-stop` and a Chrome URL intent to avoid warm GMS/Settings backoff), then reading kernel owner-match counters. No root/shell/system UID is used for the blocked traffic.
- Root/shell/system UIDs bypass `--uid-owner`; a root control probe (`nc 10.0.2.2 5037` as uid 0 → `ROOT_NC_OK`) only confirms the host/NAT path and that the REJECT is UID-scoped, not global. It is not the block evidence.
- Counters prove kernel-level owner-match enforcement for real app UIDs in this run; they are not a screenshot of an app-level connection error. `REJECT` (`icmp-port-unreachable`) actively refuses matched sockets.
- **Not covered here:** rule persistence across reboot / snapshot restore and the fail-closed `ws up`/`run` reconciliation — see the Phase 2 fail-closed work and its log. Per-UID DNAT/transparent proxy, mitmproxy/Burp redirection, and system-CA/TLS interception remain a separate, later spike (proxy profile is the emulator-wide `-http-proxy` flag; `net apply proxy` does not claim live per-UID redirect).
- Not a security boundary against a rooted/compromised workspace: root can read other users' data and flush/alter rules. The AVD/workspace remains the real isolation boundary.

## Cleanup

`bh_out` is runtime kernel state. Test containers `bh-off`/`bh-sib` and the chain are removed at the end of the fail-closed/reboot testing; the emulator is powered down (`adb emu kill`, `adb devices` empty, no residual QEMU/frida). No persistent system/image files are modified by the iptables probe (Magisk/rootAVD and frida-server from earlier phases are unchanged).
