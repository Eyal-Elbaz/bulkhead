"""Secondary-user container operations over adb. Verified against android-35/wa-lab."""
from __future__ import annotations

import re
import time
from typing import Any

from .adb import Adb

PREFIX = "bh-"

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
    _, out, _ = adb.shell(f"am get-started-user-state {uid}", timeout=20)
    return out.strip()


def start_user(adb: Adb, uid: int | str, wait: bool = True) -> dict[str, Any]:
    flag = "-w " if wait else ""
    rc, out, err = adb.shell(f"am start-user {flag}{uid}", timeout=45)
    return {"rc": rc, "output": (out + "\n" + err).strip(), "state": user_state(adb, uid)}


def switch_user(adb: Adb, uid: int | str) -> dict[str, Any]:
    rc, out, err = adb.shell(f"am switch-user {uid}", timeout=30)
    time.sleep(1.5)
    return {"rc": rc, "output": (out + "\n" + err).strip(), "current": get_current_user(adb)}


def stop_user(adb: Adb, uid: int | str) -> dict[str, Any]:
    # Android refuses to stop the current/foreground user ("Can't stop current user").
    # Move the foreground back to the owner (0) first, then stop the now-background user.
    cur = get_current_user(adb)
    switched = False
    if str(cur).strip() == str(uid).strip():
        switch_user(adb, 0)
        switched = True
        time.sleep(1.5)
    rc, out, err = adb.shell(f"am stop-user {uid}", timeout=30)
    combined = (out + "\n" + err).strip()
    if "Can't stop current user" in combined or "Switch failed" in combined:
        switch_user(adb, 0)
        time.sleep(1.5)
        rc, out, err = adb.shell(f"am stop-user {uid}", timeout=30)
        combined = (out + "\n" + err).strip()
    return {"rc": rc, "output": combined, "switched_to_owner": switched}


def remove_user(adb: Adb, uid: int | str) -> dict[str, Any]:
    rc, out, err = adb.shell(f"pm remove-user {uid}", timeout=30)
    return {"rc": rc, "output": (out + "\n" + err).strip()}


def create_user(adb: Adb, cname: str, ephemeral: bool = False) -> dict[str, Any]:
    uname = PREFIX + cname
    for u in list_users(adb):  # idempotent
        if u["name"] == uname:
            return {"name": cname, "user": uname, "id": u["id"], "existing": True, "output": "already present"}
    eph = "--ephemeral " if ephemeral else ""
    rc, out, err = adb.shell(f"pm create-user {eph}{uname}", timeout=45)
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
    rc, out, err = adb.shell(f"pm install-existing --user {uid} {package}", timeout=60)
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
    _, out, _ = adb.shell(f"pm list packages --user {uid}", timeout=40)
    return parse_packages(out)


def data_dir(uid: int | str) -> str:
    return f"/data/user/{uid}"


def launch_app(adb: Adb, uid: int | str, package: str) -> dict[str, Any]:
    start_user(adb, uid)
    sw = switch_user(adb, uid)
    time.sleep(1.0)
    intent = (f"am start --user {uid} -a android.intent.action.MAIN "
              f"-c android.intent.category.LAUNCHER -p {package}")
    rc, out, err = adb.shell(intent, timeout=35)
    combined = (out + "\n" + err).strip()
    ok = ("Starting:" in combined) and ("Error" not in combined) and ("Exception" not in combined)
    method = "am-launcher-intent"
    if not ok:  # fallback: foreground user is the container; monkey injects one launch event
        mrc, mout, merr = adb.shell(
            f"monkey -p {package} -c android.intent.category.LAUNCHER 1", timeout=35)
        mcombined = (mout + "\n" + merr).strip()
        combined += "\n[fallback monkey] " + mcombined
        method = "monkey"
        ok = ("Events injected" in mcombined) or ("//" in mcombined and "Error" not in mcombined)
    return {"ok": ok, "uid": uid, "package": package, "method": method,
            "foreground_user": sw.get("current"), "output": combined}


def remove_container(adb: Adb, cname: str) -> dict[str, Any]:
    uid, u = find_container(adb, cname)
    if uid is None:
        return {"ok": False, "error": f"container {PREFIX}{cname} not found"}
    cur = get_current_user(adb)
    if str(cur) == str(uid):
        switch_user(adb, 0)
        time.sleep(1)
    stop_user(adb, uid)
    res = remove_user(adb, uid)
    return {"ok": "Success" in res.get("output", ""), "name": cname, "id": uid, "output": res.get("output")}
