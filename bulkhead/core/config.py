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


class ConfigError(ValueError):
    """Raised when bulkhead.json is missing (explicit), unreadable, or invalid."""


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
    """Return (config, path). Absent default config -> ({}, None); invalid config raises ConfigError."""
    from .network import validate_profile

    if explicit:
        ep = _expand(explicit)
        if not ep.exists():
            raise ConfigError(f"config file not found: {ep}")
        path: Path | None = ep
    else:
        path = find_config(None)
    if path is None:
        return {}, None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(f"cannot read config {path}: {e}") from e
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ConfigError(f"invalid JSON in {path} (line {e.lineno}, col {e.colno}): {e.msg}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"invalid config {path}: top-level JSON value must be an object")
    for ws_name, wc in (data.get("workspaces") or {}).items():
        if not isinstance(wc, dict):
            continue
        for cname, cc in (wc.get("containers") or {}).items():
            if isinstance(cc, dict) and cc.get("network") is not None:
                try:
                    validate_profile(cc["network"])
                except ValueError as e:
                    raise ConfigError(
                        f"invalid config {path}: workspace {ws_name!r} container {cname!r}: {e}"
                    ) from e
    return data, path


def workspace(cfg: dict[str, Any], name: str | None) -> dict[str, Any] | None:
    if not name:
        return None
    return (cfg.get("workspaces", {}) or {}).get(name)
