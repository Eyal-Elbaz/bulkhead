# Snapshot Save/Load Verification & Stop/Remove Race Hardening

Date: 2026-12-18. AVD `wa-lab` (`system-images;android-35;google_apis;x86_64`, userdebug, `adb root`).

## 1. `stop_user` / `remove_user` Race Hardening — VERIFIED

- Updated [`../bulkhead/core/container.py`](../bulkhead/core/container.py):
  - Added `wait_not_current_user()` to switch foreground to Owner (`0`) and poll `am get-current-user` until it is no longer the target UID.
  - Updated `stop_user()` to call `wait_not_current_user()`, retry `am stop-user` on transient `"Can't stop current user"` / `"Switch failed"` races, and poll `am get-started-user-state` briefly.
  - Updated `remove_user()` with bounded retries on transient `pm remove-user` failures and a `pm list users` presence check.
- Unit tests: 11/11 passing in [`../tests/test_parsers.py`](../tests/test_parsers.py) (including mock `Adb` tests for async `switch-user` polling and `remove-user` retry).
- Live test ([`../logs/stop-rm-hardened.log`](../logs/stop-rm-hardened.log)):
  - `create racetest --net direct` → user `10` (`bh-racetest`)
  - `run racetest com.android.settings` → `ok=True`, foreground user `10`
  - `stop racetest` → `stopped user 10 (bh-racetest)`
  - `rm racetest` → `Success: removed user`
  - `pm list users` → only `UserInfo{0:Owner:4c13} running`

## 2. Snapshot Save/Load Fail-Closed Test — VERIFIED

- Raw log: [`../logs/snapshot-save-load.log`](../logs/snapshot-save-load.log)
- Booted `wa-lab` **without** `-no-snapshot` (snapshot-enabled).
- Created `snapoff --net offline` (user `11`, `bh-snapoff`) and ran `net reconcile` → `bh_out` installed with `1110000-1119999` and `1190000-1199999` `REJECT` rules + `OUTPUT -j bh_out`.
- `adb emu avd snapshot save bh-p2` → `OK` (`68M` in `avd snapshot list`).
- Killed emulator (`adb emu kill`), rebooted `wa-lab`, ran `adb emu avd snapshot load bh-p2` → `OK`.
- Post-load state:
  - `pm list users`: `Owner` (`0`) + `bh-snapoff` (`11`) present.
  - `iptables -S bh_out`: `bh_out` chain, both `REJECT` ranges, and `OUTPUT -j bh_out` jump preserved across snapshot restore.
  - `python3 -m bulkhead net reconcile`: idempotent (`iptables -S OUTPUT | grep -c bh_out` = `1`, no duplicate jump).
  - `python3 -m bulkhead run snapoff com.android.settings`: allowed (`ok=True`, foreground user `11`).
  - Cleaned up `snapoff` (`stop` + `rm` → `Success: removed user`) and deleted temporary snapshot `bh-p2`.
