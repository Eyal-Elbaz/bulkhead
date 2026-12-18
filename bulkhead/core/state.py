"""Cached device/container state under ~/.local/state/bulkhead/state.json.

The devices are the source of truth; this stores name/id/serial and desired network profile.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "bulkhead"
STATE_FILE = STATE_DIR / "state.json"


def user_key(uid: int | str, name: str | None) -> str:
    return f"{uid}:{name or ''}"


def load() -> dict[str, Any]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(errors="replace"))
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "devices": {}}


def save(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(STATE_FILE)


def set_user_network(serial: str, uid: int | str, name: str | None, profile: str) -> dict[str, Any]:
    st = load()
    umap = st.setdefault("devices", {}).setdefault(serial, {}).setdefault("users", {})
    key = user_key(uid, name)
    entry = umap.setdefault(key, {"id": int(uid), "name": name})
    entry["id"] = int(uid)
    entry["name"] = name
    entry["network"] = profile
    save(st)
    return st


def get_user_network(serial: str, uid: int | str, name: str | None) -> str | None:
    st = load()
    users = ((st.get("devices", {}) or {}).get(serial, {}) or {}).get("users", {}) or {}
    entry = users.get(user_key(uid, name))
    if isinstance(entry, dict):
        return entry.get("network")
    return None


def reconcile_device(serial: str, users: list[dict[str, Any]]) -> dict[str, Any]:
    state = load()
    state.setdefault("devices", {})
    dev = state["devices"].setdefault(serial, {})
    dev["last_seen"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    old_users = dev.get("users", {}) or {}
    merged: dict[str, Any] = {}
    for u in users:
        uid = int(u.get("id"))
        uname = u.get("name")
        key = user_key(uid, uname)
        prev = old_users.get(key)
        if not isinstance(prev, dict):
            prev = {}
        entry: dict[str, Any] = {
            "id": uid,
            "name": uname,
            "flags": u.get("flags"),
            "running": u.get("running"),
        }
        # Preserve desired per-container network profile only when (id, name) matches.
        if prev.get("network"):
            entry["network"] = prev["network"]
        merged[key] = entry
    dev["users"] = merged
    save(state)
    return state
