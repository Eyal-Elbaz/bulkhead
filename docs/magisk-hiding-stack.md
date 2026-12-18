# `wa-lab` Magisk Hiding Stack — Manual Runbook & Current State

Date: 2026-12-18. AVD `wa-lab` (`system-images;android-35;google_apis;x86_64`, userdebug, Magisk `31.1:MAGISK:R`).
Raw probe log: [`../logs/magisk-stack-probe.log`](../logs/magisk-stack-probe.log). See also `~/android-lab/README.md` §7.

## Current Verified State

- Magisk daemon: `31.1:MAGISK:R`
- `/data/adb/modules`: **empty** (no Zygisk/LSPosed/Shamiko/PIF/TrickyStore/HMA modules installed)
- `/debug_ramdisk/magisk --sqlite "SELECT * FROM settings"`: `key=bootloop|value=0` (Zygisk and Enforce DenyList are off)
- Play Integrity verdict: **NOT RUN / MANUAL** (no Play/Aurora account or GUI session automated; do not claim Basic/Device/Strong)

## Manual GUI Steps (Official Sources Only; Reboot Between Modules)

> [!IMPORTANT]
> **Standing exclusion:** Do **NOT** add `com.whatsapp` to DenyList, TrickyStore targets, or HMA scope, and do **NOT** install WhatsApp.

1. **Enable Zygisk in Magisk:**
   - Boot windowed: `emulator -avd wa-lab -no-snapshot &`
   - Open Magisk (`com.topjohnwu.magisk/.ui.MainActivity`) → Settings → **Enable Zygisk** → reboot AVD.
2. **Install modules in order** (Magisk → Modules → Install from storage; reboot after each, recording exact release URL + version + SHA-256):
   - **LSPosed (Zygisk):** `https://github.com/JingMatrix/LSPosed/releases` (or `https://github.com/LSPosed/LSPosed/releases`)
   - **Shamiko:** `https://github.com/LSPosed/LSPosed.github.io/releases`
   - **Play Integrity Fix (inject v4.x+):** `https://github.com/chiteroman/PlayIntegrityFix/releases`
   - **TrickyStore + Tricky Addon:** `https://github.com/5ec1cff/TrickyStore/releases` (configure GMS / Play Store / GSF spoof targets only; **not** WhatsApp)
   - **Hide-My-Applist (HMA):** `https://github.com/Dr-TSNG/Hide-My-Applist/releases` (enable in LSPosed; scope GMS + test apps only; **not** `com.whatsapp`)
3. **Configure DenyList:**
   - Magisk → Settings → **Enforce DenyList** → Configure DenyList:
     - `com.google.android.gms` (including `:unstable` / `com.google.android.gms.unstable` and `:persistent` / `com.google.android.gms.persistent`)
     - `com.android.vending`
     - `com.google.android.gsf`
4. **Verify Play Integrity:**
   - Install **Play Integrity API Checker** via Play Store / Aurora Store / APKMirror (log exact URL + version).
   - Record the actual on-screen **Basic**, **Device**, and **Strong** verdicts (`Strong` is expected to fail on an emulator without hardware-backed key attestation). Never claim Integrity passed from `Basic` alone.
