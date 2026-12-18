"""Minimal adb / emulator wrapper. Always targets a specific serial (-s)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .config import android_home


class AdbError(RuntimeError):
    pass


def find_adb(home: Path | None = None) -> str:
    home = home or android_home()
    cand = home / "platform-tools" / "adb"
    if cand.exists() and os.access(cand, os.X_OK):
        return str(cand)
    found = shutil.which("adb")
    if found:
        return found
    raise AdbError(f"adb not found under {cand} and not on PATH; set ANDROID_HOME / run bulkhead doctor")


def find_emulator(home: Path | None = None) -> str | None:
    home = home or android_home()
    cand = home / "emulator" / "emulator"
    if cand.exists() and os.access(cand, os.X_OK):
        return str(cand)
    return shutil.which("emulator")


def list_devices(adb_path: str) -> list[tuple[str, str]]:
    """Return [(serial, state), ...] from `adb devices`."""
    try:
        p = subprocess.run([adb_path, "devices"], capture_output=True, text=True, timeout=30)
    except (subprocess.SubprocessError, OSError) as e:
        raise AdbError(f"adb devices failed: {e}") from e
    out: list[tuple[str, str]] = []
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append((parts[0].strip(), parts[1].strip()))
    return out


class Adb:
    def __init__(self, path: str, serial: str | None = None):
        self.path = path
        self.serial = serial

    def _argv(self, args: list[str]) -> list[str]:
        base = [self.path]
        if self.serial:
            base += ["-s", self.serial]
        return base + list(args)

    def run(self, args: list[str], timeout: int = 60, input: str | None = None):
        try:
            p = subprocess.run(
                self._argv(args),
                capture_output=True,
                text=True,
                timeout=timeout,
                input=input,
            )
        except subprocess.TimeoutExpired as e:
            return 124, (e.stdout or "") if isinstance(e.stdout, str) else "", f"timeout after {timeout}s"
        except OSError as e:
            raise AdbError(f"adb invocation failed: {e}") from e
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()

    def shell(self, cmd: str, timeout: int = 60):
        # `adb shell <cmd>` takes the remote command as a single argument string.
        return self.run(["shell", cmd], timeout=timeout)

    def root(self) -> str:
        rc, out, err = self.run(["root"], timeout=30)
        time.sleep(3)
        self.run(["wait-for-device"], timeout=60)
        return (out + "\n" + err).strip()

    def wait_boot(self, timeout_s: int = 180) -> bool:
        self.run(["wait-for-device"], timeout=timeout_s)
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            rc, out, _ = self.shell("getprop sys.boot_completed", timeout=20)
            if out.strip() == "1":
                return True
            time.sleep(4)
        return False

    def getprop(self, key: str) -> str:
        _, out, _ = self.shell(f"getprop {shlex.quote(str(key))}", timeout=20)
        return out.strip()

    def emu_kill(self):
        return self.run(["emu", "kill"], timeout=20)

    def install(self, apk_path: str, timeout: int = 300):
        return self.run(["install", "-r", apk_path], timeout=timeout)
