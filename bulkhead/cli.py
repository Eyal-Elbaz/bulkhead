"""Bulkhead command-line interface. Thin argparse layer over bulkhead.core.

Every command accepts --json. Targets are `<workspace>/<container>` or just `<container>`
when a single emulator is online (ad-hoc mode against wa-lab). `bulkhead rpc` speaks
newline-delimited JSON on stdin/stdout for the Tauri sidecar (logs go to stderr/file).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from . import __version__
from .core import apps, config as cfgmod, container, network, resources, state, workspace
from .core.adb import Adb, AdbError, find_adb, find_emulator, list_devices
from .core.log import get_logger

log = get_logger("bulkhead.cli")


# ---------- helpers ----------

def split_target(target: str) -> tuple[str | None, str]:
    target = target or ""
    if "/" in target:
        ws, c = target.split("/", 1)
        return (ws or None), container.validate_container_name(c)
    return None, container.validate_container_name(target)


def resolve(args, cfg: dict[str, Any], ws_name: str | None):
    home = cfgmod.android_home(cfg)
    adb_path = find_adb(home)
    serial = getattr(args, "serial", None) or os.environ.get("ANDROID_SERIAL")
    wscfg = None
    port = None
    if ws_name:
        wscfg = cfgmod.workspace(cfg, ws_name)
        if wscfg is None:
            raise AdbError(f"unknown workspace: {ws_name!r}")
        port = wscfg.get("console_port")
        if port is None:
            raise AdbError(f"workspace {ws_name!r} has no console_port configured")
    if not serial:
        serial = workspace.resolve_serial(adb_path, port=port)
    adb = Adb(adb_path, serial)
    if wscfg and wscfg.get("avd"):
        workspace.verify_avd_name(adb, str(wscfg["avd"]))
    return adb, adb_path, serial


def cid_or_raise(adb: Adb, cname: str) -> int:
    uid, _ = container.find_container(adb, cname)
    if uid is None:
        raise AdbError(f"container '{container.PREFIX}{cname}' not found; create it with: bulkhead create {cname}")
    return uid


def emit(result: dict[str, Any], human: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(human)


# ---------- command handlers: return (result_dict, human_str) ----------

def h_doctor(args, cfg):
    home = cfgmod.android_home(cfg)
    adb_path = None
    try:
        adb_path = find_adb(home)
    except AdbError:
        pass
    lim = resources.compute_limits(cfg, adb_path)
    emu = find_emulator(home)
    cfg_path = cfgmod.find_config(getattr(args, "config", None))
    result = {"ok": True, "version": __version__, "android_home": str(home),
              "adb": adb_path, "emulator": emu, "config": str(cfg_path) if cfg_path else None,
              "limits": lim}
    human = (
        f"Bulkhead {__version__}\n"
        f"  ANDROID_HOME : {home}\n"
        f"  adb          : {adb_path or 'NOT FOUND'}\n"
        f"  emulator     : {emu or 'NOT FOUND'}\n"
        f"  config       : {cfg_path or '(none; using ad-hoc defaults)'}\n"
        f"  host         : {lim['cores']} cores, {lim['mem_total_mb']} MB RAM "
        f"({lim['mem_available_mb']} MB available), KVM={'yes' if lim['kvm'] else 'NO'}, "
        f"disk {lim['disk_free_gb']} GB free\n"
        f"  AVD budget   : ~{lim['avd_budget_mb']} MB/workspace (ram {lim['avd_ram_mb']}+{lim['avd_overhead_mb']} overhead), "
        f"reserve {lim['host_reserve_mb']} MB\n"
        f"  max parallel : {lim['max_parallel_avds']} AVDs; can start one now: "
        f"{'yes' if lim['can_start_avd_now'] else 'NO (low available RAM)'}\n"
        f"  devices      : {lim['online_devices'] or 'none online'}"
    )
    return result, human


def h_ps(args, cfg):
    adb, _, serial = resolve(args, cfg, None)
    devs = []
    lines = [f"{'SERIAL':<16} {'STATE':<8} CONTAINERS (secondary users)"]
    for s, st in list_devices(adb.path):
        users = []
        if st == "device":
            a = Adb(adb.path, s)
            users = container.list_users(a)
            state.reconcile_device(s, users)
        devs.append({"serial": s, "state": st, "users": users})
        names = ", ".join(f"{u['id']}:{u['name']}{'*' if u['running'] else ''}" for u in users) or "-"
        lines.append(f"{s:<16} {st:<8} {names}")
    return {"devices": devs}, "\n".join(lines)


def h_ws(args, cfg):
    action = args.ws_action
    name = getattr(args, "ws_name", None)
    if action == "list":
        home = cfgmod.android_home(cfg)
        emu = find_emulator(home)
        avds = workspace.list_avds(emu)
        online = list_devices(find_adb(home))
        wscfg = cfg.get("workspaces", {}) or {}
        lines = ["CONFIGURED WORKSPACES:"]
        for wn, wc in wscfg.items():
            lines.append(f"  {wn:<12} type={wc.get('type')} avd={wc.get('avd')} port={wc.get('console_port')}")
        lines.append("AVDs on disk: " + (", ".join(avds) if avds else "(none)"))
        lines.append("Online: " + (", ".join(f"{s}({st})" for s, st in online) if online else "(none)"))
        return {
            "avds": avds,
            "online": online,
            "workspaces": list(wscfg),
            "workspace_details": {
                wn: {
                    "type": wc.get("type"),
                    "avd": wc.get("avd"),
                    "console_port": wc.get("console_port"),
                }
                for wn, wc in wscfg.items()
            },
        }, "\n".join(lines)
    if action == "up":
        if not name:
            raise AdbError("workspace name is required for `ws up`")
        wc = cfgmod.workspace(cfg, name)
        home = cfgmod.android_home(cfg)
        emu = find_emulator(home)
        if wc is None:
            avds = workspace.list_avds(emu)
            if name not in avds:
                raise AdbError(f"unknown workspace or installed AVD: {name!r}")
            avd = name
            used_ports = {
                int(item["console_port"])
                for item in (cfg.get("workspaces", {}) or {}).values()
                if isinstance(item, dict) and item.get("console_port") is not None
            }
            port = workspace.available_emulator_port(used_ports)
        else:
            avd = wc.get("avd") or name
            port = int(wc.get("console_port") or 5554)
        logf = Path.home() / "android-lab" / "artifacts" / f"emulator-bulkhead-{avd}.log"
        info = workspace.launch_detached(
            avd, port, logf, emu_path=emu, headless=not getattr(args, "visible", False)
        )
        if getattr(args, "wait", False):
            ser = f"emulator-{port}"
            a = Adb(find_adb(cfgmod.android_home(cfg)), ser)
            a.wait_boot(240)
            try:
                a.root()
            except Exception:
                pass
            a.wait_boot(120)
            rec = network.reconcile_from_state(a, ser, cfg=cfg, ws_name=name)
            if not rec.get("ok"):
                raise AdbError(f"failed to reconcile offline rules on {ser}: {rec.get('failed_cmd')} {rec.get('output')}")
            info["reconciled_uids"] = rec.get("uids")
            return info, (f"{avd} booted on {ser}; re-applied bh_out offline rules for {rec.get('uids')}; "
                          f"pid {info['pid']}.")
        return info, (f"launching {avd} on port {port} (pid {info['pid']}); wait for boot_completed then "
                      f"`bulkhead net reconcile` (or re-run `ws up --wait`) before launching offline containers.")
    if action == "down":
        adb, _, serial = resolve(args, cfg, name)
        out = workspace.emu_kill(adb)
        return {"serial": serial, **out}, f"emu kill sent to {serial}: {out.get('output','')}"
    raise AdbError(f"`ws {action}` is not automated in the v1 CLI; use scripts/10_create_avds.sh / avdmanager, "
                   f"then `bulkhead ws list`.")


def h_create(args, cfg):
    ws_name, cname = split_target(args.target)
    raw_net = getattr(args, "net", None)
    net = network.validate_profile(raw_net) if raw_net is not None else "direct"
    adb, _, serial = resolve(args, cfg, ws_name)
    res = container.create_user(adb, cname, ephemeral=getattr(args, "ephemeral", False))
    users = container.list_users(adb)
    state.reconcile_device(serial, users)
    if res.get("id") is not None:
        state.set_user_network(serial, res["id"], res.get("user"), net)
        res["network"] = net
    human = (f"container {res.get('user')} -> user id {res.get('id')} "
             f"({'already existed' if res.get('existing') else 'created'}"
             f"{', ephemeral' if res.get('ephemeral') else ''}"
             f", net={net}) on {serial}")
    return res, human


def h_rm(args, cfg):
    ws_name, cname = split_target(args.target)
    adb, _, serial = resolve(args, cfg, ws_name)
    res = container.remove_container(adb, cname)
    state.reconcile_device(serial, container.list_users(adb))
    return res, res.get("output") or (f"removed {cname}" if res.get("ok") else res.get("error", "remove failed"))


def h_stop(args, cfg):
    ws_name, cname = split_target(args.target)
    adb, _, _ = resolve(args, cfg, ws_name)
    uid = cid_or_raise(adb, cname)
    res = container.stop_user(adb, uid)
    return res, f"stopped user {uid} ({container.PREFIX}{cname}): {res.get('output','')}"


def h_add_app(args, cfg):
    ws_name, cname = split_target(args.target)
    adb, _, _ = resolve(args, cfg, ws_name)
    uid = cid_or_raise(adb, cname)
    res = apps.add_app(adb, uid, args.spec)
    return res, res.get("output") or f"added {args.spec} to {cname} (user {uid})"


PROXY_LIKE_PROFILES = {"proxy", "burp", "mitmproxy", "killswitch"}


def h_run(args, cfg):
    pkg = container.validate_package_name(getattr(args, "package", None) or "")
    ws_name, cname = split_target(args.target)
    adb, _, serial = resolve(args, cfg, ws_name)
    uid, _ = container.find_container(adb, cname)
    if uid is None:
        if getattr(args, "rm", False):
            cr = container.create_user(adb, cname, ephemeral=True)
            uid = cr.get("id")
        if uid is None:
            raise AdbError(f"container {container.PREFIX}{cname} not found; bulkhead create {cname}")

    profile = network.resolve_profile(cfg, serial, uid, cname, ws_name=ws_name)

    # Fail closed: never launch a restricted container whose enforcement is unconfirmed.
    if profile in PROXY_LIKE_PROFILES:
        raise AdbError(
            f"refusing to launch '{cname}': network profile '{profile}' per-UID proxy/killswitch "
            f"enforcement is not available in this build (separate interception/CA spike). Set the "
            f"container network to 'direct' or complete proxy/CA work; fail-closed.")
    if profile == "offline":
        ok, detail = network.confirm_offline(adb, uid)
        if not ok:
            raise AdbError(
                f"refusing to launch '{cname}': offline profile NOT confirmed applied ({detail}). "
                f"The emulator may have rebooted and lost runtime iptables state; run "
                f"`bulkhead net reconcile` (or `ws up --wait`) to re-apply before launch.")

    res = container.launch_app(adb, uid, pkg)
    return res, (f"launched {pkg} in {container.PREFIX}{cname} (user {uid}) via {res.get('method')}; "
                 f"foreground user {res.get('foreground_user')}; ok={res.get('ok')}\n{res.get('output','')}")


def h_net(args, cfg):
    if getattr(args, "net_action", None) == "reconcile":
        adb, _, serial = resolve(args, cfg, None)
        try:
            adb.root()
        except Exception:
            pass
        adb.run(["wait-for-device"], timeout=60)
        adb.wait_boot(timeout_s=180)
        res = network.reconcile_from_state(adb, serial, cfg=cfg)
        if not res.get("ok"):
            raise AdbError(f"net reconcile failed on {serial}: {res.get('failed_cmd')} {res.get('output')}")
        return res, (f"reconciled offline bh_out rules for {res.get('uids')} on {serial}\n"
                     f"{res.get('output', '')[-600:]}")

    uid = getattr(args, "uid", None)
    adb = None
    if uid is None and getattr(args, "target", None):
        ws_name, cname = split_target(args.target)
        adb, _, _ = resolve(args, cfg, ws_name)
        uid, _ = container.find_container(adb, cname)
    if uid is None:
        raise AdbError("net needs --uid <androidUserId> or an online <ws>/<container> target")
    prof = args.profile
    if args.net_action == "verify":
        if adb is None:
            _ws, _cn = split_target(getattr(args, "target", "") or "")
            adb, _, _ = resolve(args, cfg, _ws)
        off_uid = uid
        sib_uid = None
        sib_t = getattr(args, "sibling", None)
        if sib_t:
            _sws, scn = split_target(sib_t)
            if _sws:
                sadb, _, _ = resolve(args, cfg, _sws)
            else:
                sadb = adb
            sib_uid, _ = container.find_container(sadb, scn)
            if sib_uid is None:
                raise AdbError(f"sibling container '{scn}' not found")
        pkg = container.validate_package_name(getattr(args, "package", None) or "com.android.settings")
        rep = network.verify(adb, off_uid, sib_uid=sib_uid, package=pkg)
        return rep, rep.get("human", "")
    if args.net_action == "plan":
        p = network.plan(uid, prof, host=getattr(args, "host", None), port=getattr(args, "port", None))
        lines = list(p.get("iptables", []))
        lines += [f"# emulator flag: {f}" for f in p.get("emulator_flags", [])]
        lines += [f"# note: {n}" for n in p.get("notes", [])]
        p["mutates_device"] = False
        return p, "\n".join(lines) + "\n[plan only] apply with: bulkhead net apply <target> --profile " \
                                     f"{prof} --confirm  (experimental; needs root + xt_owner)"
    if args.net_action == "status":
        if adb is None:
            raise AdbError("net status needs an online <ws>/<container> target")
        out = network.status(adb)
        return {"ok": True, "uid": uid, "output": out}, out or "(no bh_out rules / iptables unavailable)"
    # apply
    if not getattr(args, "confirm", False):
        raise AdbError("net apply mutates root iptables; re-run with --confirm "
                       "(experimental; xt_owner/netd persistence unverified on this image)")
    cname = None
    if adb is None:
        ws_name, cname = split_target(getattr(args, "target", "") or "")
        adb, _, _ = resolve(args, cfg, ws_name)
    elif getattr(args, "target", None):
        _, cname = split_target(args.target)
    res = network.apply(adb, uid, prof, host=getattr(args, "host", None),
                        port=getattr(args, "port", None), cfg=cfg, cname=cname)
    return res, res.get("output", "applied")


def h_rpc(args, cfg):
    from . import rpc  # lazy: avoids cli<->rpc import cycle
    rc = rpc.serve(cfg)
    return {"rc": rc}, ""


HANDLERS = {
    "doctor": h_doctor, "ps": h_ps, "list": h_ps, "status": h_ps,
    "ws": h_ws, "create": h_create, "rm": h_rm, "stop": h_stop,
    "add-app": h_add_app, "run": h_run, "launch": h_run,
    "net": h_net, "rpc": h_rpc,
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bulkhead", description="Android per-app/workspace isolation manager")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    p.add_argument("--serial", help="adb serial (default: auto / ANDROID_SERIAL)")
    p.add_argument("--config", help="path to bulkhead.json")
    p.add_argument("-V", "--version", action="version", version=f"bulkhead {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="host/SDK/KVM/resource checks")
    sub.add_parser("ps", aliases=["list", "status"], help="devices, workspaces and containers")

    wsp = sub.add_parser("ws", help="workspace (AVD) operations")
    wsp.add_argument("ws_action", choices=["list", "up", "down", "create", "rm", "reconcile"])
    wsp.add_argument("ws_name", nargs="?")
    wsp.add_argument("--wait", action="store_true", help="after up: wait for boot, root, and re-apply network rules")

    cp = sub.add_parser("create", help="create a container (secondary user bh-<name>)")
    cp.add_argument("target", help="[<workspace>/]<container>")
    cp.add_argument("--ephemeral", action="store_true", help="disposable user removed on stop")
    cp.add_argument("--image"); cp.add_argument("--net")

    rp = sub.add_parser("rm", help="remove a container and its user")
    rp.add_argument("target")

    sp = sub.add_parser("stop", help="stop a container's user")
    sp.add_argument("target")

    ap = sub.add_parser("add-app", help="enable/install an app into a container")
    ap.add_argument("target"); ap.add_argument("spec", help="installed:<pkg> | <pkg> | <file.apk>")

    runp = sub.add_parser("run", aliases=["launch"], help="start user, switch, launch an app")
    runp.add_argument("target"); runp.add_argument("package"); runp.add_argument("--rm", action="store_true")

    netp = sub.add_parser("net", help="per-container network profiles (plan/apply/status/verify/reconcile)")
    netp.add_argument("net_action", choices=["plan", "apply", "status", "verify", "reconcile"])
    netp.add_argument("target", nargs="?", help="[<ws>/]<container> (optional if --uid)")
    netp.add_argument("--profile", choices=["direct", "offline", "proxy"], default="direct")
    netp.add_argument("--uid", type=int, help="Android user id (offline plan without a device)")
    netp.add_argument("--host"); netp.add_argument("--port", type=int)
    netp.add_argument("--confirm", action="store_true", help="required to actually apply root iptables rules")
    netp.add_argument("--sibling", help="[<ws>/]<container> direct-profile control for net verify")
    netp.add_argument("--package", default="com.android.settings", help="launchable app used to generate traffic")

    sub.add_parser("rpc", help="newline-delimited JSON-RPC on stdin/stdout (Tauri sidecar)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg, _ = cfgmod.load_config(getattr(args, "config", None))
        result, human = HANDLERS[args.cmd](args, cfg)
        if args.cmd == "rpc":
            return int(result.get("rc", 0))  # rpc already wrote JSONL to stdout
        emit(result, human, args.json)
        return 0 if result.get("ok", True) else 1
    except (AdbError, cfgmod.ConfigError, ValueError) as e:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(e)}, indent=2))
        else:
            print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - top-level CLI safety
        log.exception("unhandled error")
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": repr(e)}, indent=2))
        else:
            print(f"error: {e!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
