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
    """Source simple `export K=V` / `K=V` lines from the wa-lab env.sh into os.environ.

    Values are expanded against the real environment plus exports already
    applied from the file (env.sh order puts ANDROID_HOME/JAVA_HOME before PATH).
    PATH is prepended with any missing, existing bin segments rather than being
    ignored by setdefault, so bare adb/emulator/java resolve in spawned children.
    """
    path = path or DEFAULT_ENV_FILE
    if not path or not path.exists():
        return
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return
    for raw in lines:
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
        if not key or not key.isidentifier():
            continue
        expanded = os.path.expanduser(os.path.expandvars(val))
        if key == "PATH":
            current = os.environ.get("PATH", "")
            cur_parts = [p for p in current.split(os.pathsep) if p]
            cur_set = set(cur_parts)
            prepend = []
            for seg in expanded.split(os.pathsep):
                seg = seg.strip()
                if not seg or seg in cur_set:
                    continue
                if os.path.isdir(seg):
                    prepend.append(seg)
                    cur_set.add(seg)
            if prepend:
                os.environ["PATH"] = os.pathsep.join(prepend) + os.pathsep + current
            # ANDROID_HOME/JAVA_HOME are applied via their own lines above;
            # PATH already exists in the environment, so setdefault would no-op.
            continue
        # setdefault: do not override an explicitly present (e.g. desktop) value.
        os.environ.setdefault(key, expanded)


SDK_FALLBACK_ROOTS = [
    Path.home() / "Android" / "Sdk",
    Path("/opt/android-sdk"),
    Path("/usr/lib/android-sdk"),
]


def _looks_like_sdk(p: Path) -> bool:
    """True only for a path that actually contains SDK tooling."""
    try:
        return (
            (p / "platform-tools" / "adb").exists()
            or (p / "emulator" / "emulator").exists()
            or (p / "cmdline-tools").exists()
        )
    except OSError:
        return False


def android_home(cfg: dict[str, Any] | None = None) -> Path:
    apply_env_file()
    candidates: list[Path] = []
    sdk = (cfg or {}).get("sdk", {}) if isinstance(cfg, dict) else {}
    val = sdk.get("android_home", "auto")
    if val and val != "auto":
        candidates.append(_expand(val))
    env = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if env:
        candidates.append(_expand(env))
    candidates.extend(SDK_FALLBACK_ROOTS)

    # Prefer the first candidate that is a real SDK; this recovers from a stale,
    # empty, or unexpanded ANDROID_HOME in the GUI/desktop launch environment.
    for c in candidates:
        if c and _looks_like_sdk(c):
            return c

    # Nothing validated: return the configured/env candidate so Doctor shows
    # what was set, else the conventional default; adb/emulator also try PATH.
    for c in candidates:
        if c:
            return c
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
