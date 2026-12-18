"""Workspace = an AVD/emulator. Listing, serial resolution, up/down.

Detached `up` is best-effort process management; the normal lab flow boots wa-lab
via the documented background command. Container operations target a running serial.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .adb import Adb, AdbError, find_emulator, list_devices


def list_avds(emu_path: str | None) -> list[str]:
    if not emu_path:
        return []
    try:
        p = subprocess.run([emu_path, "-list-avds"], capture_output=True, text=True, timeout=30)
        return [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]
    except (subprocess.SubprocessError, OSError):
        return []


def resolve_serial(adb_path: str, port: int | None = None, serial_arg: str | None = None) -> str:
    if serial_arg:
        return serial_arg
    devs = [s for s, st in list_devices(adb_path) if st == "device"]
    if port:
        cand = f"emulator-{port}"
        if cand in devs:
            return cand
    emus = sorted(s for s in devs if s.startswith("emulator-"))
    if len(devs) == 1:
        return devs[0]
    if emus:
        return emus[0]
    if devs:
        return devs[0]
    raise AdbError("no online emulator/device; start a workspace with `bulkhead ws up <ws>` "
                   "or boot wa-lab (see ~/android-lab/README.md)")


def emu_kill(adb: Adb) -> dict[str, Any]:
    rc, out, err = adb.emu_kill()
    return {"rc": rc, "output": (out + "\n" + err).strip()}


def launch_detached(avd: str, port: int, logfile: Path,
                    emu_path: str | None = None) -> dict[str, Any]:
    emu = emu_path or find_emulator()
    if not emu:
        raise AdbError("emulator binary not found; set ANDROID_HOME / install the emulator package")
    logfile.parent.mkdir(parents=True, exist_ok=True)
    lf = open(logfile, "ab")  # noqa: SIM115 (detached child outlives this handle on purpose)
    args = [emu, "-avd", avd, "-port", str(port), "-no-window", "-no-snapshot",
            "-no-boot-anim", "-no-audio"]
    try:
        proc = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
            start_new_session=True, close_fds=True,
        )
    except OSError as e:
        lf.close()
        raise AdbError(f"failed to launch emulator: {e}") from e
    return {"pid": proc.pid, "avd": avd, "port": port, "log": str(logfile),
            "note": "emulator starting headless; wait for sys.boot_completed=1 then `bulkhead ps`"}
