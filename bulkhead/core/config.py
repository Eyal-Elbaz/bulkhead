"""Config loading, env-file sourcing, and SDK path resolution. Stdlib only."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = Path.home() / "android-lab" / "env.sh"
DEFAULT_CONFIG_SEARCH = [
    Path("bulkhead.json"),
    Path.home() / ".config" / "bulkhead" / "bulkhead.json",
    PROJECT_ROOT / "config" / "bulkhead.example.json",
]


def _expand(p: str | os.PathLike[str]) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(p))))


def apply_env_file(path: Path | None = None) -> None:
    """Source simple `export K=V` / `K=V` lines from the wa-lab env.sh into os.environ defaults."""
    path = path or DEFAULT_ENV_FILE
    if not path or not path.exists():
        return
    try:
        for raw in path.read_text(errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key.isidentifier():
                os.environ.setdefault(key, val)
    except OSError:
        pass


def android_home(cfg: dict[str, Any] | None = None) -> Path:
    apply_env_file()
    sdk = (cfg or {}).get("sdk", {}) if isinstance(cfg, dict) else {}
    val = sdk.get("android_home", "auto")
    if val and val != "auto":
        return _expand(val)
    env = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if env:
        return _expand(env)
    return Path.home() / "Android" / "Sdk"


def find_config(explicit: str | None = None) -> Path | None:
    if explicit:
        p = _expand(explicit)
        return p if p.exists() else None
    env_cfg = os.environ.get("BULKHEAD_CONFIG")
    if env_cfg:
        p = _expand(env_cfg)
        if p.exists():
            return p
    for cand in DEFAULT_CONFIG_SEARCH:
        try:
            if cand.exists():
                return cand
        except OSError:
            continue
    return None


def load_config(explicit: str | None = None) -> tuple[dict[str, Any], Path | None]:
    """Return (config, path). Missing file -> ({}, None); never raises for absent config."""
    path = find_config(explicit)
    if path is None:
        return {}, None
    try:
        data = json.loads(path.read_text(errors="replace"))
        if not isinstance(data, dict):
            return {}, path
        return data, path
    except (OSError, json.JSONDecodeError):
        return {}, path


def workspace(cfg: dict[str, Any], name: str | None) -> dict[str, Any] | None:
    if not name:
        return None
    return (cfg.get("workspaces", {}) or {}).get(name)
