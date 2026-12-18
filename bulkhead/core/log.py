"""Logging for Bulkhead.

Uses a source-checkout ``<root>/logs`` directory when it is a real, writable
directory. When running from a read-only zipapp (``bulkhead.pyz``) or a
non-writable checkout, falls back to the per-user XDG state directory; if even
that is unavailable, stderr logging is always present and file logging is
skipped. Logging setup must never crash the CLI.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOGGER_NAME = "bulkhead"
_CONFIGURED = False


def _candidate_log_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get("BULKHEAD_LOG_DIR")
    if env:
        dirs.append(Path(env).expanduser())

    # Normal source checkout: <root>/logs next to the bulkhead/ package.
    # Inside a zipapp, PROJECT_ROOT is the .pyz archive file itself, so is_dir()
    # is False and this candidate is correctly skipped.
    try:
        if PROJECT_ROOT.is_dir() and (PROJECT_ROOT / "bulkhead").is_dir():
            dirs.append(PROJECT_ROOT / "logs")
    except OSError:
        pass

    xdg = os.environ.get("XDG_STATE_HOME")
    state_base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    dirs.append(state_base / "bulkhead" / "logs")
    return dirs


def _resolve_log_dir() -> Path | None:
    for d in _candidate_log_dirs():
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".write-probe"
            probe.touch()
            probe.unlink(missing_ok=True)
            return d
        except OSError:
            continue
    return None


def get_logger(name: str = LOGGER_NAME) -> logging.Logger:
    global _CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    if _CONFIGURED:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    sh = logging.StreamHandler(stream=sys.stderr)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    log_dir = _resolve_log_dir()
    if log_dir is not None:
        try:
            fh = logging.FileHandler(log_dir / "bulkhead.log", encoding="utf-8")
            fh.setFormatter(fmt)
            logger.addHandler(fh)
        except OSError:
            pass  # stderr-only is always available

    logger.propagate = False
    _CONFIGURED = True
    return logger
