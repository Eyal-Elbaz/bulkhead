"""Cached device/container state under ~/.local/state/bulkhead/state.json.

The devices are the source of truth; this is only a name<->id/serial cache.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "bulkhead"
STATE_FILE = STATE_DIR / "state.json"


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
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except OSError:
        # State cache is best-effort; never fail an operation over it.
        pass


def reconcile_device(serial: str, users: list[dict[str, Any]]) -> dict[str, Any]:
    state = load()
    state.setdefault("devices", {})
    dev = state["devices"].setdefault(serial, {})
    dev["last_seen"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    old_users = dev.get("users", {}) or {}
    merged: dict[str, Any] = {}
    for u in users:
        uid = str(u.get("id"))
        prev = old_users.get(uid, {}) or {}
        entry = {"name": u.get("name"), "flags": u.get("flags"), "running": u.get("running")}
        # Preserve desired per-container network profile across user-list rebuilds.
        if prev.get("network"):
            entry["network"] = prev["network"]
        merged[uid] = entry
    dev["users"] = merged
    save(state)
    return state
