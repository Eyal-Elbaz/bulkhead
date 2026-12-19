"""Newline-delimited JSON-RPC sidecar for the Tauri GUI.

Protocol: one JSON request per stdin line, one JSON response per stdout line.
  Request:  {"id": 1, "method": "ps", "params": {...}}
  Response: {"id": 1, "result": {...}}  or  {"id": 1, "error": {"message": "..."}}
Stdout is protocol-only; all logging goes to stderr / the log file. Long-running
device ops still return a single result (progress events are a later addition).
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .core import config as cfgmod
from .core.log import get_logger

log = get_logger("bulkhead.rpc")

# method -> (cli HANDLERS key, fixed Namespace attrs)
METHODS: dict[str, tuple[str, dict[str, Any]]] = {
    "doctor": ("doctor", {}),
    "ps": ("ps", {}), "list": ("ps", {}), "status": ("ps", {}),
    "ws.list": ("ws", {"ws_action": "list"}),
    "ws.up": ("ws", {"ws_action": "up"}),
    "ws.down": ("ws", {"ws_action": "down"}),
    "create": ("create", {}),
    "rm": ("rm", {}),
    "stop": ("stop", {}),
    "add-app": ("add-app", {}), "add_app": ("add-app", {}),
    "run": ("run", {}), "launch": ("run", {}),
    "net.plan": ("net", {"net_action": "plan"}),
    "net.status": ("net", {"net_action": "status"}),
    "net.apply": ("net", {"net_action": "apply"}),
    "net.verify": ("net", {"net_action": "verify"}),
    "net.reconcile": ("net", {"net_action": "reconcile"}),
}

_DEFAULTS: dict[str, Any] = dict(
    json=True, serial=None, config=None,
    target=None, package=None, spec=None,
    ephemeral=False, rm=False, image=None, net=None,
    ws_action=None, ws_name=None, name=None, visible=False,
    net_action=None, profile="direct", uid=None, host=None, port=None, confirm=False,
)


def _dispatch(method: str, params: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    from .cli import HANDLERS  # lazy: avoid cli<->rpc import cycle

    if method not in METHODS:
        raise ValueError(f"unknown method: {method}")
    handler_key, fixed = METHODS[method]
    ns = argparse.Namespace(**_DEFAULTS)
    if params:
        for k, v in params.items():
            setattr(ns, k, v)
    for k, v in fixed.items():
        setattr(ns, k, v)
    # ws.* params.name maps to the positional ws_name Namespace attr.
    if handler_key == "ws" and getattr(ns, "name", None) and not getattr(ns, "ws_name", None):
        ns.ws_name = ns.name
    ns.cmd = handler_key
    handler = HANDLERS[handler_key]
    result, _human = handler(ns, cfg)
    return result if isinstance(result, dict) else {"ok": True, "result": result}


def serve(cfg: dict[str, Any] | None = None) -> int:
    cfg = cfg if cfg is not None else {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rid: Any = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            method = req.get("method")
            params = req.get("params") or {}
            result = _dispatch(method, params, cfg)
            resp = {"id": rid, "result": result}
        except Exception as e:  # noqa: BLE001 - report per-request, keep serving
            log.exception("rpc request failed")
            resp = {"id": rid, "error": {"type": e.__class__.__name__, "message": str(e)}}
        sys.stdout.write(json.dumps(resp, default=str) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve(cfgmod.load_config()[0]))
