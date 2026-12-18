#!/usr/bin/env bash
# Bulkhead Phase 0 feasibility spike — re-runnable.
# Boots/waits for wa-lab, gets adb root, exercises the secondary-user container
# primitives, logs everything to ../logs/spike.log, then cleans up test users.
# Real output only; no gate is marked passed without the command output.
set -u

# --- environment / SDK ---
[ -f "$HOME/android-lab/env.sh" ] && . "$HOME/android-lab/env.sh"
export JAVA_HOME="${JAVA_HOME:-$HOME/android-lab/jdk}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"

ADB="$ANDROID_HOME/platform-tools/adb"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$HERE/../logs/spike.log"
mkdir -p "$(dirname "$LOG")"

# If no device is online, start wa-lab headless (normal cold boot).
if ! "$ADB" devices | grep -qE 'emulator-[0-9]+\s+device'; then
  echo "[spike] no online emulator; starting wa-lab headless..." | tee -a "$LOG"
  "$ANDROID_HOME/emulator/emulator" -avd wa-lab -no-window -no-snapshot \
    -no-boot-anim -no-audio > "$HOME/android-lab/artifacts/emulator-bulkhead.log" 2>&1 &
  EMU_PID=$!
  echo "[spike] emulator pid=$EMU_PID" | tee -a "$LOG"
fi

timeout 180 "$ADB" wait-for-device
BOOTED=0
for i in $(seq 1 40); do
  bc=$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
  [ "$bc" = "1" ] && { BOOTED=1; break; }
  sleep 5
done
echo "[spike] boot_completed=$BOOTED after ~$((i*5))s"

"$ADB" root >/dev/null 2>&1
sleep 4
"$ADB" wait-for-device
for i in $(seq 1 15); do "$ADB" shell getprop sys.boot_completed 2>/dev/null | grep -q 1 && break; sleep 2; done

get_uid(){ "$ADB" shell pm list users 2>/dev/null | tr -d '\r' | grep -F "$1" \
  | sed -n 's/.*UserInfo{\([0-9][0-9]*\):.*/\1/p' | head -1; }

{
echo "===== BULKHEAD PHASE 0 SPIKE $(date -Is) ====="
echo "avd=wa-lab image=system-images/android-35/google_apis/x86_64 ; adb root expected"
echo "--- identity ---"
"$ADB" shell id 2>&1 | tr -d '\r'; echo
echo -n "ro.build.type="; "$ADB" shell getprop ro.build.type 2>&1 | tr -d '\r'; echo
echo -n "ro.debuggable="; "$ADB" shell getprop ro.debuggable 2>&1 | tr -d '\r'; echo
echo -n "ro.product.cpu.abi="; "$ADB" shell getprop ro.product.cpu.abi 2>&1 | tr -d '\r'; echo

echo "--- user manager ---"
echo -n "pm get-max-users: "; "$ADB" shell pm get-max-users 2>&1 | tr -d '\r'; echo
"$ADB" shell pm list users 2>&1 | tr -d '\r'
echo -n "am get-current-user: "; "$ADB" shell am get-current-user 2>&1 | tr -d '\r'; echo
"$ADB" shell dumpsys user 2>&1 | tr -d '\r' | grep -iE "max running|mMaxRunningUsers|MaxUsers|UserInfo|State:" | head -20

echo "--- create secondary user bh-spike ---"
"$ADB" shell pm create-user bh-spike 2>&1 | tr -d '\r'; echo
sleep 3
"$ADB" shell pm list users 2>&1 | tr -d '\r'
SID=$(get_uid bh-spike)
echo "PARSED_SID=$SID"

if [ -n "$SID" ]; then
  echo "--- start / switch / launch in user $SID ---"
  timeout 30 "$ADB" shell am start-user -w "$SID" 2>&1 | tr -d '\r'; echo " start rc=$?"
  echo -n "state: "; "$ADB" shell am get-started-user-state "$SID" 2>&1 | tr -d '\r'; echo
  timeout 25 "$ADB" shell am switch-user "$SID" 2>&1 | tr -d '\r'; echo " switch rc=$?"
  sleep 3
  "$ADB" shell wm dismiss-keyguard 2>&1 | tr -d '\r'
  echo -n "current user: "; "$ADB" shell am get-current-user 2>&1 | tr -d '\r'; echo
  "$ADB" shell pm install-existing --user "$SID" com.android.settings 2>&1 | tr -d '\r'; echo
  "$ADB" shell pm list packages --user "$SID" 2>&1 | tr -d '\r' | grep -i settings || echo "(settings not listed for $SID)"
  timeout 25 "$ADB" shell am start --user "$SID" -a android.settings.SETTINGS 2>&1 | tr -d '\r'; echo " am start rc=$?"
  sleep 4
  "$ADB" shell dumpsys activity activities 2>&1 | tr -d '\r' | grep -iE "topResumedActivity|ResumedActivity" | head -4
  "$ADB" shell ls -ld "/data/user/$SID" 2>&1 | tr -d '\r'
  echo -n "user0 packages: "; "$ADB" shell pm list packages --user 0 2>/dev/null | tr -d '\r' | wc -l
  echo -n "user$SID packages: "; "$ADB" shell pm list packages --user "$SID" 2>/dev/null | tr -d '\r' | wc -l
else
  echo "SID empty: create-user did not yield a secondary user (blocker/finding)."
fi

echo "--- ephemeral flag (bh-eph) ---"
"$ADB" shell pm create-user --ephemeral bh-eph 2>&1 | tr -d '\r'
sleep 2; EID=$(get_uid bh-eph); echo "EPH_ID=$EID"
if [ -n "$EID" ]; then
  "$ADB" shell am start-user "$EID" 2>&1 | tr -d '\r' | head -2
  "$ADB" shell am stop-user "$EID" 2>&1 | tr -d '\r' | head -2
  "$ADB" shell pm remove-user "$EID" 2>&1 | tr -d '\r' | head -2
fi

echo "--- cleanup: owner + remove bh-spike ---"
"$ADB" shell am switch-user 0 2>&1 | tr -d '\r' | head -2
sleep 2
if [ -n "$SID" ]; then
  "$ADB" shell am stop-user "$SID" 2>&1 | tr -d '\r' | head -2
  "$ADB" shell pm remove-user "$SID" 2>&1 | tr -d '\r' | head -2
fi
"$ADB" shell pm list users 2>&1 | tr -d '\r'

echo "--- host resources ---"
grep -E "MemTotal|MemAvailable" /proc/meminfo | tr '\n' ' '; echo
echo -n "cores: "; nproc; echo -n "kvm: "; test -r /dev/kvm && test -w /dev/kvm && echo rw || echo no
df -h "$HOME" | tail -1
echo "===== BULKHEAD PHASE 0 SPIKE END $(date -Is) ====="
} 2>&1 | tee "$LOG"

echo "[spike] log -> $LOG"
