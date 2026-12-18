# Bulkhead fail-closed network gating + post-boot reconcile

Date: 2026-12-18. AVD `wa-lab`, `system-images;android-35;google_apis;x86_64`, userdebug, `adb root`. Raw log: [`../logs/fail-closed.log`](../logs/fail-closed.log). Builds on [`net-verify.md`](net-verify.md).

## Policy

A container's desired network profile is resolved from workspace config (`bulkhead.json` → `workspaces.<ws>.containers.<c>.network`), else the cached profile in `state.json` (set by `bulkhead create <c> --net <profile>`), else `direct`.

- `offline`: enforcement is the runtime `bh_out` owner-match `REJECT` rules (see net-verify). Before `run` launches anything, `network.confirm_offline(adb, uid)` reads the **live** ruleset (`iptables -S bh_out` + the `OUTPUT` jump). If the jump or the uid's `--uid-owner … -j REJECT` rule is missing, `run` **refuses to start the user/app** (fail closed) and points the operator at `net reconcile` / `ws up`.
- `proxy` / `burp` / `mitmproxy` / `killswitch`: per-UID DNAT/transparent redirect + CA are not implemented in this build (separate interception/CA spike). `run` refuses these profiles rather than silently launching unconfirmed traffic. Set the container to `direct` to use it now.
- `direct` / unset: no owner restrictions; `run` is allowed.

`state.reconcile_device` preserves each user's cached `network` across `pm list users` rebuilds.

## Reboot test — VERIFIED (cold guest restart loses runtime rules)

Profiles registered idempotently over the existing users: `bh-off` (Android user 10) `net=offline`, `bh-sib` (11) `net=direct`. Pre-reboot `bh_out` held the off REJECT ranges `1010000-1019999` + `1090000-1099999`, the sib RETURN ranges, and the `OUTPUT -j bh_out` jump.

After `adb reboot` + wait for `sys.boot_completed=1`:

```
Users:
	UserInfo{0:Owner:4c13} running
	UserInfo{10:bh-off:410}
	UserInfo{11:bh-sib:410}

post-reboot: iptables -S bh_out
iptables: No chain/target/match by that name.
no bh_out jump in OUTPUT (runtime rules lost on cold reboot)
```

Secondary users persist in `/data`; runtime iptables/netd state does not.

**Fail-closed refusal before reconcile** — `bulkhead run off com.android.settings`:

```
error: refusing to launch 'off': offline profile NOT confirmed applied
(jump=False reject_owner_rule=False range=1010000-1019999). The emulator may have
rebooted and lost runtime iptables state; run `bulkhead net reconcile`
(or `ws up`) to re-apply before launch.
current foreground user after refused run: 0   (no switch / no app launch)
```

**Re-apply (post-boot / `ws up --wait` shared path)** — `bulkhead net reconcile`:

```
reconciled offline bh_out rules for [10] on emulator-5554
-N bh_out
-A bh_out -m owner --uid-owner 1010000-1019999 -j REJECT --reject-with icmp-port-unreachable
-A bh_out -m owner --uid-owner 1090000-1099999 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -j bh_out
```

`reconcile_from_state` reads `state.json` offline profiles for the serial and rebuilds base chain + jump + all offline REJECT rules idempotently (v4+v6, one flush/rebuild so multiple containers don't flush each other). `ws up --wait` boots a stopped AVD, waits for boot/root, and calls the same reconcile.

**Launch allowed after reconcile** — `bulkhead run off com.android.settings`:

```
launched com.android.settings in bh-off (user 10) via am-launcher-intent; foreground user 10; ok=True
topResumedActivity=ActivityRecord{… u10 com.android.settings/.Settings …}
```

## Snapshot load — NOT LIVE-VERIFIED (honest gap)

The lab AVD is booted with `-no-snapshot`. Console probes returned:

```
adb emu avd snapshot list -> "There is no snapshot available." / OK
adb emu avd snapshot save bh-p2 -> "OK"   (rc=0)
```

Under `-no-snapshot` the manual `save` may be ephemeral/non-persistent, and **snapshot save→quit→load was not exercised**. The fail-closed reconcile is idempotent and runs on every post-boot/`ws up` path, so a restored snapshot either already contains the runtime rules (jump `-C` check is a no-op) or gets them re-applied; but snapshot-specific persistence/restore is **not** claimed as tested. To verify: boot `wa-lab` **without** `-no-snapshot`, apply rules, `avd snapshot save`, quit, `avd snapshot load`, and confirm both the restored rules and a subsequent `net reconcile`. Cold-reboot volatile-state fail-closed (the important case) is verified above.

## Teardown race + final cleanup — VERIFIED

`am switch-user` is asynchronous; an immediate `am stop-user` / `pm remove-user` can race the foreground transition (`Switch failed: -2 (Can't stop current user)`, and one `pm remove-user` printed `Error: couldn't remove user id 10` before `Success: removed user`). `bh-sib` removed cleanly; `bh-off` (10) lingered after the first pass. On a verification reboot:

```
users before: Owner 0 running, bh-off 10
am switch-user 0 ; sleep ; am get-current-user -> 0
am stop-user 10 ; pm remove-user 10 -> Success: removed user
users after: UserInfo{0:Owner:4c13} running     (only Owner)
bh_out_removed_or_absent
adb emu kill -> OK ; adb devices empty ; no residual qemu/frida
```

Runtime `bh_out` is discarded by power-off regardless; the persistent secondary-user accounts were explicitly removed and confirmed via `pm list users`. A poll-until-foreground-changed hardening of `stop_user`/`remove_container` is a follow-up; the manual robust sequence (switch to owner → wait → stop → remove → verify) is what was used and is reproducible.
