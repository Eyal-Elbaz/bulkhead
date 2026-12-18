# Bulkhead Phase 0 — feasibility findings

Date: 2026-12-18 (Manjaro host, kernel 7.3.4-3-MANJARO, user `eyale`).
AVD: `wa-lab`, image `system-images;android-35;google_apis;x86_64` rev 9 (Google APIs, **not** Play Store), `userdebug`, `ro.debuggable=1`, `ro.build.type=userdebug`, ABI x86_64. `adb root` works (`uid=0(root) … context=u:r:su:s0`). KVM accel PASS. Raw log: `../logs/spike.log`; reproducible script: `../scripts/00_spike_verify.sh`.

## Verdict: GO — secondary-user container backend is scriptable headless

Every core primitive needed for the Docker-like "container = secondary Android user" model worked from the host over `adb`/root with no on-device GUI interaction.

## Verified results (real output)

| Check | Command | Result |
| --- | --- | --- |
| Root shell | `adb shell id` | `uid=0(root) … context=u:r:su:s0` |
| Max users | `pm get-max-users` | `Maximum supported users: 4` (owner + up to 3 secondary/human profiles; running-user cap is a separate resource, not stressed) |
| List users | `pm list users` | initially `UserInfo{0:Owner:4c13} running` |
| Create user | `pm create-user bh-spike` | `Success: created user id 10`; list shows `UserInfo{10:bh-spike:400}` |
| Start + unlock | `am start-user -w 10` / `am get-started-user-state 10` | `Success: user started`, rc=0; state `RUNNING_UNLOCKED` (no credential/setup-wizard block on this emulator) |
| Foreground switch | `am switch-user 10` / `am get-current-user` | rc=0; current user `10` |
| Enable system app in user | `pm install-existing --user 10 com.android.settings` | `Package com.android.settings installed for user: 10`; appears in `pm list packages --user 10` |
| Launch in user | `am start --user 10 -a android.settings.SETTINGS` | `Starting: Intent …`, rc=0; `topResumedActivity=ActivityRecord{… u10 com.android.settings/.homepage.SettingsHomepageActivity t1000003}`; tokens `u10`, `UserHandle{10}`, `userId=10` |
| Per-user data | `ls -ld /data/user/10` | `drwxrwx--x 243 system system … /data/user/10`, populated with per-user app dirs; distinct from `/data/user/0` |
| Per-user UID ranges | `dumpsys account` authenticator UIDs | owner GMS `uid=10143`; user-10 GMS `uid=1010143` = `10*100000 + 10143` → confirms `userId*100000 + appId`, the basis for future `iptables -m owner --uid-owner` network profiles |
| Package isolation | `pm list packages --user 0/10 \| wc -l` | user0 `242`, user10 `241` (per-user enabled state differs; data/accounts/UIDs separate) |
| Ephemeral user | `pm create-user --ephemeral bh-eph` → start → stop → remove | flag accepted; `Success: created user id 11`, `Success: user started`, `Success: removed user` |
| Cleanup | `am switch-user 0`; `am stop-user`; `pm remove-user 10/11` | `Success: removed user` for both; final `pm list users` = only `UserInfo{0:Owner}` |
| Host resources | `/proc/meminfo`, `nproc`, `/dev/kvm`, `df` | MemTotal ~16 GB, MemAvailable ~5.9 GB, 12 cores, KVM rw, `/home` 215 GB free |

Notes:
- New secondary users reach `RUNNING_UNLOCKED` and the foreground user can be switched headless on this no-lock-credential emulator. On a device/profile with a lock credential or enforced setup wizard, `am start-user` may stop at `RUNNING_LOCKED`; the manager should detect state via `am get-started-user-state` and report the manual unlock/setup step rather than assume.
- `pm help create-user` prints the general `pm` help (the `pm help <subcommand>` form is unreliable); the `--ephemeral` flag was confirmed empirically (create succeeded with it), not from clean help text. Prefer `cmd user …` / `pm create-user` behavior checks in code.

## Deferred / NOT verified this spike (do not claim)

- **Reboot + snapshot persistence/timings:** test users were removed after the spike, so persistence of an actual container across reboot was not re-measured; whole-AVD snapshots remain `adb emu avd snapshot save/load` (coarse, workspace-level, not per-container). Userdata persistence of `/data/user/<id>` is standard Android but was not separately timed here.
- **Network profiles (Phase 2):** `xt_owner` per-UID `iptables`/`ip6tables` rules, netd chain persistence, DNAT/redirect to `10.0.2.2:<port>` (Burp invisible / mitmproxy modes), per-user VPN fallback, and `-http-proxy`/`-tcpdump` smoke tests were **not** run. The UID-range formula is confirmed; enforcement/proxy/TLS behavior is not.
- **System CA (Phase 2):** android-35 conscrypt APEX (`/apex/com.android.conscrypt/cacerts`) tmpfs/bind-mount injection was **not** tested; treat system-wide CA trust as likely-limited and document if it fails. User-store CAs are ignored by most apps targeting API 24+.
- **Personal Play workspace:** `system-images;android-35;google_apis_playstore;x86_64` and AVD `bh-personal` were **not** downloaded/created. It needs a large SDK install, manual Play Store sign-in, and `adb root` is expected to be refused on the production build; secondary-user creation there may be shell-restricted. Personal apps/accounts remain manual and user-driven.
- **Concurrent running-user stress:** only `pm get-max-users = 4` was read; the separate max *running* users and RAM under several started users/AVDs were not exhausted. `doctor` should use host MemAvailable at runtime plus the 2 GB AVD + ~1 GB overhead budget and the `min(floor((RAM-reserve)/budget), cores//2, 3)` cap, overridable in config.
- **Work Profile / DPC backend:** deferred (TestDPC/Shelter provisioning + one-profile-per-parent-user limit). Secondary users + separate AVDs cover the v1 Docker-like model.

## Consequence for the plan

Proceed with the **secondary-user container backend + host Python CLI** (Phase 1). The adb command surface to wrap is the verified set above (`pm create-user/list/remove-user`, `am start-user/stop-user/switch-user/get-current-user/get-started-user-state`, `pm install-existing`, `pm list packages --user`, `am start --user`, `dumpsys activity`/`dumpsys user`, `/data/user/<id>`). Network, CA, Play workspace, and GUI/Tauri remain later phases with their own gates and manual steps.
