"""Per-container network profiles.

Android secondary-user app UIDs live in ranges derived from the Android user id:
  app UIDs:        userId*100000 + 10000..19999   (e.g. user 10, GMS 10143 -> 1010143)
  isolated/zygote: userId*100000 + 90000..99999   (browser renderers, app zygotes)

Filtering uses root `iptables -m owner --uid-owner` in a dedicated `bh_out` chain.
This is a research convenience, NOT a security boundary: root/system UIDs are not
matched, and a rooted workspace can flush the chain. xt_owner availability and netd
chain persistence are UNVERIFIED on wa-lab (Phase 2) — `plan` is offline/deterministic;
`apply` is experimental and requires --confirm + a rooted device.
"""
from __future__ import annotations

from typing import Any

from .adb import Adb

CHAIN = "bh_out"
APP_MIN, APP_MAX = 10_000, 19_999
ISO_MIN, ISO_MAX = 90_000, 99_999
KNOWN_PROFILES = frozenset({"direct", "offline", "proxy", "burp", "mitmproxy", "killswitch"})


def validate_profile(profile: str | None) -> str:
    """Normalize and validate a container network profile name."""
    norm = (profile or "direct").strip().lower()
    if norm not in KNOWN_PROFILES:
        raise ValueError(
            f"unknown network profile {profile!r}; expected one of: {', '.join(sorted(KNOWN_PROFILES))}"
        )
    return norm


def _find_workspace_for_serial(cfg: dict[str, Any] | None, serial: str,
                               ws_name: str | None = None) -> dict[str, Any] | None:
    workspaces = (cfg or {}).get("workspaces", {}) or {}
    if ws_name:
        wc = workspaces.get(ws_name)
        return wc if isinstance(wc, dict) else None
    for wc in workspaces.values():
        if isinstance(wc, dict) and wc.get("console_port") is not None:
            if f"emulator-{int(wc['console_port'])}" == serial:
                return wc
    return None


def resolve_profile(cfg: dict[str, Any] | None, serial: str, uid: int | str,
                    cname: str, ws_name: str | None = None) -> str:
    """Resolve desired network profile: workspace config > state cache > direct."""
    from . import state as _state

    profile: str | None = None
    wscfg = _find_workspace_for_serial(cfg, serial, ws_name=ws_name)
    if wscfg:
        profile = ((wscfg.get("containers", {}) or {}).get(cname, {}) or {}).get("network")
    if not profile:
        profile = _state.get_user_network(serial, uid, f"bh-{cname}")
    return validate_profile(profile)


def user_app_uid_range(user_id: int) -> tuple[int, int]:
    base = int(user_id) * 100_000
    return base + APP_MIN, base + APP_MAX


def isolated_uid_range(user_id: int) -> tuple[int, int]:
    base = int(user_id) * 100_000
    return base + ISO_MIN, base + ISO_MAX


def _iptables_cmds(user_id: int, profile: str, ipv6: bool) -> list[str]:
    ipt = "ip6tables" if ipv6 else "iptables"
    lo, hi = user_app_uid_range(user_id)
    ilo, ihi = isolated_uid_range(user_id)
    cmds = [
        f"{ipt} -N {CHAIN} 2>/dev/null; {ipt} -C OUTPUT -j {CHAIN} 2>/dev/null || {ipt} -I OUTPUT -j {CHAIN}",
        f"{ipt} -F {CHAIN}",
    ]
    if profile == "offline":
        for a, b in ((lo, hi), (ilo, ihi)):
            cmds.append(f"{ipt} -A {CHAIN} -m owner --uid-owner {a}-{b} -j REJECT")
    # direct / proxy: flush bh_out (no owner REJECT). Proxy is enforced workspace-wide
    # via the emulator http-proxy flag; per-UID DNAT redirect is experimental/unverified.
    return cmds


def plan(user_id: int, profile: str, host: str | None = None, port: int | None = None) -> dict[str, Any]:
    profile = validate_profile(profile)
    iptables: list[str] = []
    for ipv6 in (False, True):
        iptables.extend(_iptables_cmds(user_id, profile, ipv6))

    emulator_flags: list[str] = []
    notes: list[str] = []
    if profile == "offline":
        notes.append("offline: REJECT app+isolated UID ranges for this container in bh_out (v4+v6).")
    elif profile == "proxy":
        h = host or "10.0.2.2"
        p = int(port or 8080)
        emulator_flags.append(f"-http-proxy http://{h}:{p}")
        notes.append("Workspace-wide proxy is an emulator flag (restart AVD to apply); per-UID DNAT/"
                     "transparent redirect to the host proxy is experimental and NOT verified on this image.")
        notes.append("killswitch intent: keep offline REJECT rules until proxy connectivity is confirmed.")
    else:
        notes.append("direct: bh_out flushed; no owner-match restrictions for this container.")

    return {
        "ok": True, "uid": int(user_id), "profile": profile, "chain": CHAIN,
        "iptables": iptables, "emulator_flags": emulator_flags, "notes": notes,
        "mutates_device": False,
    }


def status(adb: Adb) -> str:
    _, out, err = adb.shell(f"iptables -S {CHAIN} 2>/dev/null; ip6tables -S {CHAIN} 2>/dev/null", timeout=30)
    return (out + "\n" + err).strip()


def counters(adb: Adb, chain: str = CHAIN) -> str:
    """Verbose packet/byte counter listing (`-L <chain> -v -x -n`, v4) for parsing."""
    _, out, err = adb.shell(f"iptables -L {shlex.quote(chain)} -v -x -n 2>/dev/null", timeout=30)
    return (out + "\n" + err).strip()


def apply(adb: Adb, user_id: int, profile: str, host: str | None = None,
          port: int | None = None, cfg: dict[str, Any] | None = None,
          cname: str | None = None) -> dict[str, Any]:
    """Persist desired profile for `user_id` and rebuild `bh_out` from the full desired set."""
    from . import container as _container
    from . import state as _state

    prof = validate_profile(profile)
    p = plan(user_id, prof, host, port)
    serial = getattr(adb, "serial", None)
    if serial:
        users = _container.list_users(adb)
        if users:
            _state.reconcile_device(serial, users)
        uname = f"bh-{cname}" if cname else None
        if not uname:
            for u in users:
                if int(u.get("id", -1)) == int(user_id):
                    uname = u.get("name")
                    break
        if not uname:
            st = _state.load()
            for entry in ((st.get("devices", {}) or {}).get(serial, {}) or {}).get("users", {}).values():
                if isinstance(entry, dict) and entry.get("id") == int(user_id):
                    uname = entry.get("name")
                    break
        _state.set_user_network(serial, int(user_id), uname or f"user-{user_id}", prof)
        rec = reconcile_from_state(adb, serial, cfg=cfg)
        return {
            "ok": bool(rec.get("ok")),
            "uid": int(user_id),
            "profile": prof,
            "rc": rec.get("rc", 0),
            "output": rec.get("output", ""),
            "chain_status": rec.get("chain", ""),
            "reconciled_uids": rec.get("uids", []),
            "emulator_flags": p["emulator_flags"],
            "notes": p["notes"],
        }
    # Fallback when adb has no serial (offline/unit test without serial): reconcile single uid.
    rec = reconcile_offline(adb, [int(user_id)] if prof == "offline" else [])
    return {
        "ok": bool(rec.get("ok")),
        "uid": int(user_id),
        "profile": prof,
        "rc": rec.get("rc", 0),
        "output": rec.get("output", ""),
        "chain_status": rec.get("chain", ""),
        "emulator_flags": p["emulator_flags"],
        "notes": p["notes"],
    }


# ----- verification: real app-UID traffic + owner-match counters -----
# The `su <appuid>` path is unusable on the userdebug image (AOSP debug su exec
# semantics + missing inet supplementary groups). Instead we launch a real app
# in each secondary user via monkey and read the bh_out rule packet/byte counters.
import re  # noqa: E402  (mid-file import keeps the feature in one append block)
import shlex  # noqa: E402
import time  # noqa: E402

_COUNTER_RE = re.compile(r"UID match\s+(\d+)-(\d+)")
_PKTS_RE = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\S+)")


def parse_counters(text: str) -> dict[tuple[int, int], dict[str, Any]]:
    """Parse `iptables -L <chain> -v -x -n` into {(lo,hi): {pkts,bytes,target}}."""
    rows: dict[tuple[int, int], dict[str, Any]] = {}
    for line in (text or "").splitlines():
        m_uid = _COUNTER_RE.search(line)
        m_num = _PKTS_RE.match(line)
        if not (m_uid and m_num):
            continue
        lo, hi = int(m_uid.group(1)), int(m_uid.group(2))
        rows[(lo, hi)] = {
            "pkts": int(m_num.group(1)),
            "bytes": int(m_num.group(2)),
            "target": m_num.group(3),
        }
    return rows


def _monkey_launch(adb: Adb, user_id: int, package: str, wait_s: int) -> None:
    """Start a secondary user and generate real app-UID network traffic.

    Warm Settings/GMS can back off, so cold-start the target and also fire a VIEW
    intent at a network-active browser (Chrome) when present; monkey is the
    always-available fallback wake. OUTPUT packets are still counted by the
    owner REJECT/RETURN rules even when the actual connection is refused.
    """
    qu = shlex.quote(str(user_id))
    qp = shlex.quote(package)
    adb.shell(f"am start-user {qu}", timeout=30)
    adb.shell(f"pm install-existing --user {qu} {qp}", timeout=40)
    adb.shell(f"pm install-existing --user {qu} com.android.chrome", timeout=40)
    adb.shell(f"am switch-user {qu}", timeout=30)
    time.sleep(2)
    adb.shell(f"am force-stop --user {qu} {qp}", timeout=20)
    adb.shell(f"am start --user {qu} -a android.intent.action.VIEW "
              f"-d https://example.com/ -p com.android.chrome", timeout=25)
    adb.shell(f"monkey -p {qp} -c android.intent.category.LAUNCHER 1", timeout=30)
    time.sleep(wait_s)
    adb.shell(f"monkey -p {qp} -c android.intent.category.LAUNCHER 1", timeout=30)
    time.sleep(max(3, wait_s // 2))


VERIFY_CHAIN = "bh_verify"


def verify(adb: Adb, off_uid: int, sib_uid: int | None = None,
           package: str = "com.android.settings", wait_s: int = 7) -> dict[str, Any]:
    """Prove offline-container block + sibling allow using a temporary verify chain.

    Uses `bh_verify` so `bh_out` and other containers' live rules are never flushed.
    """
    off_a, off_b = user_app_uid_range(off_uid)
    off_ia, off_ib = isolated_uid_range(off_uid)
    v4 = "iptables"
    setup = [
        f"{v4} -S {VERIFY_CHAIN} >/dev/null 2>&1 || {v4} -N {VERIFY_CHAIN}",
        f"{v4} -C OUTPUT -j {VERIFY_CHAIN} 2>/dev/null || {v4} -I OUTPUT -j {VERIFY_CHAIN}",
        f"{v4} -F {VERIFY_CHAIN}",
        f"{v4} -A {VERIFY_CHAIN} -m owner --uid-owner {off_a}-{off_b} -j REJECT",
        f"{v4} -A {VERIFY_CHAIN} -m owner --uid-owner {off_ia}-{off_ib} -j REJECT",
    ]
    sib_a = sib_b = sib_ia = sib_ib = None
    if sib_uid is not None:
        sib_a, sib_b = user_app_uid_range(sib_uid)
        sib_ia, sib_ib = isolated_uid_range(sib_uid)
        setup += [
            f"{v4} -A {VERIFY_CHAIN} -m owner --uid-owner {sib_a}-{sib_b} -j RETURN",
            f"{v4} -A {VERIFY_CHAIN} -m owner --uid-owner {sib_ia}-{sib_ib} -j RETURN",
        ]
    try:
        for cmd in setup:
            rc, out, err = adb.shell(cmd, timeout=30)
            if rc != 0:
                raise RuntimeError(f"verify setup failed ({cmd}): {out} {err}".strip())

        _monkey_launch(adb, off_uid, package, wait_s)
        if sib_uid is not None:
            _monkey_launch(adb, sib_uid, package, wait_s)
        adb.shell("am switch-user 0", timeout=30)
        time.sleep(1)

        raw = counters(adb, chain=VERIFY_CHAIN)  # verbose -L bh_verify -v -x -n packet/byte counters (v4)
        counts = parse_counters(raw)
    finally:
        for cleanup_cmd in (
            f"{v4} -D OUTPUT -j {VERIFY_CHAIN} 2>/dev/null || true",
            f"{v4} -F {VERIFY_CHAIN} 2>/dev/null || true",
            f"{v4} -X {VERIFY_CHAIN} 2>/dev/null || true",
        ):
            adb.shell(cleanup_cmd, timeout=20)

    def pkts(lo: int, hi: int) -> int:
        return int(counts.get((lo, hi), {}).get("pkts", 0))

    off_reject_pkts = pkts(off_a, off_b) + pkts(off_ia, off_ib)
    off_reject_targets = {counts.get((off_a, off_b), {}).get("target"),
                          counts.get((off_ia, off_ib), {}).get("target")}
    off_blocked = off_reject_pkts > 0 and "REJECT" in off_reject_targets

    sib_return_pkts = 0
    sib_allowed: bool | None = None
    if sib_uid is not None:
        sib_return_pkts = pkts(sib_a, sib_b) + pkts(sib_ia, sib_ib)
        sib_targets = {counts.get((sib_a, sib_b), {}).get("target"),
                       counts.get((sib_ia, sib_ib), {}).get("target")}
        sib_allowed = sib_return_pkts > 0 and "RETURN" in sib_targets

    ok = off_blocked and (sib_allowed if sib_uid is not None else True)
    lines = [
        f"bulkhead net verify  off=user {off_uid} ({off_a}-{off_b})"
        + (f"  sibling=user {sib_uid} ({sib_a}-{sib_b})" if sib_uid is not None else "  (no sibling)"),
        f"  offline REJECT app-UID packets: {off_reject_pkts}  ->  {'BLOCKED' if off_blocked else 'NO TRAFFIC/UNPROVEN'}",
    ]
    if sib_uid is not None:
        lines.append(f"  sibling RETURN app-UID packets: {sib_return_pkts}  ->  "
                     f"{'ALLOWED (no reject rule for sibling)' if sib_allowed else 'NO SIBLING TRAFFIC/UNPROVEN'}")
    lines += ["", f"iptables -L {VERIFY_CHAIN} -v -x -n:", raw.strip() or "(empty)"]
    return {
        "ok": bool(ok), "verified": bool(ok), "offline_uid": off_uid, "sibling_uid": sib_uid,
        "off_reject_pkts": off_reject_pkts, "off_blocked": off_blocked,
        "sib_return_pkts": sib_return_pkts, "sib_allowed": sib_allowed,
        "package": package, "chain": VERIFY_CHAIN, "iptables_v": raw,
        "human": "\n".join(lines),
    }


def confirm_offline(adb: Adb, uid: int) -> tuple[bool, str]:
    """Fail-closed check: verify exact OUTPUT jump and REJECT rules via `iptables -C` (v4+v6)."""
    lo, hi = user_app_uid_range(uid)
    ilo, ihi = isolated_uid_range(uid)
    checks: list[tuple[str, str]] = []
    for ipt in ("iptables", "ip6tables"):
        checks.append((f"{ipt} OUTPUT jump", f"{ipt} -C OUTPUT -j {CHAIN}"))
        checks.append((f"{ipt} app REJECT", f"{ipt} -C {CHAIN} -m owner --uid-owner {lo}-{hi} -j REJECT"))
        checks.append((f"{ipt} isolated REJECT", f"{ipt} -C {CHAIN} -m owner --uid-owner {ilo}-{ihi} -j REJECT"))
    failed: list[str] = []
    for label, cmd in checks:
        rc, _, err = adb.shell(cmd, timeout=30)
        if rc != 0:
            failed.append(f"{label} (rc={rc}: {err})" if err else f"{label} (rc={rc})")
    return (not failed), ("all v4+v6 -C checks passed" if not failed else "missing: " + "; ".join(failed))


def reconcile_offline(adb: Adb, offline_uids: list[int]) -> dict[str, Any]:
    """Idempotently (re)create bh_out and install offline REJECT rules for all uids (v4+v6).

    Runs each command individually and checks every exit code so no failure is masked.
    """
    uids = sorted({int(u) for u in offline_uids if u is not None})
    cmds: list[str] = []
    for ipt in ("iptables", "ip6tables"):
        cmds.append(f"{ipt} -S {CHAIN} >/dev/null 2>&1 || {ipt} -N {CHAIN}")
        cmds.append(f"{ipt} -C OUTPUT -j {CHAIN} 2>/dev/null || {ipt} -I OUTPUT -j {CHAIN}")
        cmds.append(f"{ipt} -F {CHAIN}")
        for uid in uids:
            a, b = user_app_uid_range(uid)
            ia, ib = isolated_uid_range(uid)
            cmds.append(f"{ipt} -A {CHAIN} -m owner --uid-owner {a}-{b} -j REJECT")
            cmds.append(f"{ipt} -A {CHAIN} -m owner --uid-owner {ia}-{ib} -j REJECT")
    outputs: list[str] = []
    for cmd in cmds:
        rc, out, err = adb.shell(cmd, timeout=30)
        msg = ((out or "") + "\n" + (err or "")).strip()
        if msg:
            outputs.append(msg)
        if rc != 0:
            return {"ok": False, "uids": uids, "rc": rc, "failed_cmd": cmd,
                    "output": "\n".join(outputs), "chain": status(adb)}
    return {"ok": True, "uids": uids, "rc": 0,
            "output": "\n".join(outputs), "chain": status(adb)}


def reconcile_from_state(adb: Adb, serial: str, cfg: dict[str, Any] | None = None,
                         ws_name: str | None = None) -> dict[str, Any]:
    """Re-apply offline rules for every container whose resolved profile is offline."""
    from . import state as _state  # local import keeps any future cycle away
    st = _state.load()
    dev = (st.get("devices", {}) or {}).get(serial, {}) or {}
    users = dev.get("users", {}) or {}
    uids: list[int] = []
    for key, v in users.items():
        if not isinstance(v, dict):
            continue
        raw_id = v.get("id")
        if raw_id is None and str(key).split(":", 1)[0].isdigit():
            raw_id = int(str(key).split(":", 1)[0])
        if raw_id is None or int(raw_id) == 0:
            continue
        uname = str(v.get("name") or "")
        cname = uname[3:] if uname.startswith("bh-") else uname
        if resolve_profile(cfg, serial, int(raw_id), cname, ws_name=ws_name) == "offline":
            uids.append(int(raw_id))
    res = reconcile_offline(adb, uids)
    res["serial"] = serial
    res["source"] = "config + state.json offline profiles"
    return res
