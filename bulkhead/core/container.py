"""Secondary-user container operations over adb. Verified against android-35/wa-lab."""
from __future__ import annotations

import re
import shlex
import time
from typing import Any

from .adb import Adb

PREFIX = "bh-"
CONTAINER_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")


def validate_container_name(cname: str) -> str:
    val = (cname or "").strip()
    if not CONTAINER_NAME_RE.match(val):
        raise ValueError(
            f"invalid container name {cname!r}: must match ^[a-z0-9][a-z0-9_-]{{0,31}}$"
        )
    return val


def validate_package_name(package: str) -> str:
    val = (package or "").strip()
    if not PACKAGE_NAME_RE.match(val):
        raise ValueError(f"invalid Android package name {package!r}")
    return val

# UserInfo{10:bh-spike:400}   or   UserInfo{0:Owner:4c13} running
_USER_RE = re.compile(r"UserInfo\{(\d+):([^:}]*):([0-9a-fA-F]+)\}\s*(\w+)?")
_CREATED_RE = re.compile(r"created user id (\d+)", re.IGNORECASE)


def parse_users(text: str) -> list[dict[str, Any]]:
    users: list[dict[str, Any]] = []
    for m in _USER_RE.finditer(text or ""):
        users.append({
            "id": int(m.group(1)),
            "name": m.group(2),
            "flags": m.group(3),
            "running": (m.group(4) or "").lower() == "running",
            "kind": "owner" if m.group(1) == "0" else (
                "container" if m.group(2).startswith(PREFIX) else "profile/other"),
        })
    return users


def list_users(adb: Adb) -> list[dict[str, Any]]:
    _, out, _ = adb.shell("pm list users", timeout=30)
    return parse_users(out)


def get_current_user(adb: Adb) -> str:
    _, out, _ = adb.shell("am get-current-user", timeout=20)
    return out.strip().splitlines()[-1].strip() if out.strip() else ""


def user_state(adb: Adb, uid: int | str) -> str:
    _, out, _ = adb.shell(f"am get-started-user-state {shlex.quote(str(uid))}", timeout=20)
    return out.strip()


def start_user(adb: Adb, uid: int | str, wait: bool = True) -> dict[str, Any]:
    flag = "-w " if wait else ""
    rc, out, err = adb.shell(f"am start-user {flag}{shlex.quote(str(uid))}", timeout=45)
    return {"rc": rc, "output": (out + "\n" + err).strip(), "state": user_state(adb, uid)}


def switch_user(adb: Adb, uid: int | str) -> dict[str, Any]:
    rc, out, err = adb.shell(f"am switch-user {shlex.quote(str(uid))}", timeout=30)
    time.sleep(1.5)
    return {"rc": rc, "output": (out + "\n" + err).strip(), "current": get_current_user(adb)}


def wait_not_current_user(adb: Adb, uid: int | str, timeout_s: float = 15.0,
                          poll_s: float = 0.5) -> tuple[bool, bool]:
    """Ensure foreground user is not `uid` by switching to Owner (0) and polling.

    Returns (switched_to_owner, is_clear).
    """
    target = str(uid).strip()
    cur = get_current_user(adb).strip()
    if cur != target:
        return False, True
    adb.shell("am switch-user 0", timeout=30)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        time.sleep(poll_s)
        cur = get_current_user(adb).strip()
        if cur and cur != target:
            return True, True
    return True, get_current_user(adb).strip() != target


def stop_user(adb: Adb, uid: int | str, timeout_s: float = 15.0,
              retries: int = 3) -> dict[str, Any]:
    """Stop a secondary user after polling until it is no longer foreground."""
    switched, clear = wait_not_current_user(adb, uid, timeout_s=timeout_s)
    rc, combined = 1, ""
    for attempt in range(retries):
        rc, out, err = adb.shell(f"am stop-user {shlex.quote(str(uid))}", timeout=30)
        combined = (out + "\n" + err).strip()
        if "Can't stop current user" not in combined and "Switch failed" not in combined:
            break
        if attempt < retries - 1:
            sw2, clear = wait_not_current_user(adb, uid, timeout_s=timeout_s)
            switched = switched or sw2
            time.sleep(0.5)
    # Wait briefly for user state to settle away from RUNNING_UNLOCKED/LOCKED.
    deadline = time.monotonic() + 5.0
    state = user_state(adb, uid)
    while "RUNNING" in state and time.monotonic() < deadline:
        time.sleep(0.5)
        state = user_state(adb, uid)
    return {"rc": rc, "output": combined, "switched_to_owner": switched,
            "foreground_clear": clear, "state": state}


def remove_user(adb: Adb, uid: int | str, retries: int = 4,
                delay_s: float = 1.0) -> dict[str, Any]:
    """Remove a user with bounded retries for transient pm remove-user races."""
    rc, combined = 1, ""
    for attempt in range(retries):
        rc, out, err = adb.shell(f"pm remove-user {shlex.quote(str(uid))}", timeout=30)
        combined = (out + "\n" + err).strip()
        if "Success" in combined:
            break
        # Check if the user is already gone despite a non-Success message.
        if all(str(u["id"]) != str(uid) for u in list_users(adb)):
            break
        if attempt < retries - 1:
            time.sleep(delay_s)
    gone = all(str(u["id"]) != str(uid) for u in list_users(adb))
    return {"rc": rc, "output": combined, "removed": gone}


def create_user(adb: Adb, cname: str, ephemeral: bool = False) -> dict[str, Any]:
    uname = PREFIX + cname
    for u in list_users(adb):  # idempotent
        if u["name"] == uname:
            return {"name": cname, "user": uname, "id": u["id"], "existing": True, "output": "already present"}
    eph = "--ephemeral " if ephemeral else ""
    rc, out, err = adb.shell(f"pm create-user {eph}{shlex.quote(uname)}", timeout=45)
    combined = (out + "\n" + err).strip()
    uid = None
    m = _CREATED_RE.search(combined)
    if m:
        uid = int(m.group(1))
    if uid is None:  # fall back to re-listing by name
        for u in list_users(adb):
            if u["name"] == uname:
                uid = u["id"]
                break
    return {"name": cname, "user": uname, "id": uid, "ephemeral": ephemeral,
            "existing": False, "output": combined, "ok": uid is not None}


def find_container(adb: Adb, cname: str) -> tuple[int | None, dict[str, Any] | None]:
    uname = PREFIX + cname
    for u in list_users(adb):
        if u["name"] == uname:
            return u["id"], u
    return None, None


def install_existing(adb: Adb, uid: int | str, package: str) -> dict[str, Any]:
    rc, out, err = adb.shell(
        f"pm install-existing --user {shlex.quote(str(uid))} {shlex.quote(package)}", timeout=60
    )
    return {"uid": uid, "package": package, "output": (out + "\n" + err).strip(), "rc": rc}


def parse_packages(text: str) -> set[str]:
    """Parse `pm list packages [--user N]` output into a set of package names."""
    pkgs: set[str] = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("package:"):
            pkgs.add(line[len("package:"):].strip())
    return pkgs


def packages(adb: Adb, uid: int | str) -> set[str]:
    _, out, _ = adb.shell(f"pm list packages --user {shlex.quote(str(uid))}", timeout=40)
    return parse_packages(out)


def data_dir(uid: int | str) -> str:
    return f"/data/user/{uid}"


def launch_app(adb: Adb, uid: int | str, package: str) -> dict[str, Any]:
    start_user(adb, uid)
    sw = switch_user(adb, uid)
    time.sleep(1.0)
    intent = (f"am start --user {shlex.quote(str(uid))} -a android.intent.action.MAIN "
              f"-c android.intent.category.LAUNCHER -p {shlex.quote(package)}")
    rc, out, err = adb.shell(intent, timeout=35)
    combined = (out + "\n" + err).strip()
    ok = ("Starting:" in combined) and ("Error" not in combined) and ("Exception" not in combined)
    method = "am-launcher-intent"
    if not ok:  # fallback: foreground user is the container; monkey injects one launch event
        mrc, mout, merr = adb.shell(
            f"monkey -p {shlex.quote(package)} -c android.intent.category.LAUNCHER 1", timeout=35)
        mcombined = (mout + "\n" + merr).strip()
        combined += "\n[fallback monkey] " + mcombined
        method = "monkey"
        ok = ("Events injected" in mcombined) or ("//" in mcombined and "Error" not in mcombined)
    return {"ok": ok, "uid": uid, "package": package, "method": method,
            "foreground_user": sw.get("current"), "output": combined}


def remove_container(adb: Adb, cname: str) -> dict[str, Any]:
    uid, _ = find_container(adb, cname)
    if uid is None:
        return {"ok": False, "error": f"container {PREFIX}{cname} not found"}
    stop_res = stop_user(adb, uid)
    res = remove_user(adb, uid)
    ok = ("Success" in res.get("output", "")) or bool(res.get("removed"))
    return {"ok": ok, "name": cname, "id": uid, "output": res.get("output"),
            "stop": stop_res}
