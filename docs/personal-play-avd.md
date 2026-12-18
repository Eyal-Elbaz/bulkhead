# Personal Play AVD (`bh-personal`)

Date: 2026-12-18. Image: `system-images;android-35;google_apis_playstore;x86_64` (`x86_64-35_r09`).
Logs: [`../logs/personal-avd-sdk.log`](../logs/personal-avd-sdk.log), [`../logs/personal-avd-create.log`](../logs/personal-avd-create.log), [`../logs/personal-avd-verify.log`](../logs/personal-avd-verify.log).

## Verified Capabilities & Restrictions

- **AVD created:** `bh-personal` (`-d pixel_6`), `ro.build.type=user`, `ro.debuggable=0`, `ro.build.tags=release-keys`.
- **`adb root` refused (expected):** `adbd cannot run as root in production builds` (`id` remains `uid=2000(shell)` `context=u:r:shell:s0`).
- **Secondary-user containers ALLOWED over `adb shell`:**
  - `pm get-max-users` → `Maximum supported users: 4`
  - `pm create-user bh-test` → `Success: created user id 10`
  - `pm remove-user 10` → `Success: removed user` (back to `Owner` only).
- **Implication for Bulkhead:** `bh-personal` can run `direct` secondary-user containers unrooted, while per-container `iptables` (`offline` / `bh_out`) requires a rooted workspace like `wa-lab`.

## Manual Play Store Sign-In (Human Only)

Boot windowed when ready to sign in with a dedicated account:

```sh
source ~/android-lab/env.sh
emulator -avd bh-personal -no-snapshot &
```

No Google account was signed in and no WhatsApp or third-party APK was installed.
