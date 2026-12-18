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
    profile = (profile or "direct").lower()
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


def counters(adb: Adb) -> str:
    """Verbose packet/byte counter listing (`-L <chain> -v -x -n`, v4) for parsing."""
    _, out, err = adb.shell(f"iptables -L {CHAIN} -v -x -n 2>/dev/null", timeout=30)
    return (out + "\n" + err).strip()


def apply(adb: Adb, user_id: int, profile: str, host: str | None = None,
          port: int | None = None) -> dict[str, Any]:
    p = plan(user_id, profile, host, port)
    script = "\n".join(p["iptables"])
    rc, out, err = adb.shell(script, timeout=60)
    combined = (out + "\n" + err).strip()
    chain = status(adb)
    return {
        "ok": rc == 0, "experimental": True, "uid": int(user_id), "profile": profile,
        "rc": rc, "output": combined, "chain_status": chain,
        "emulator_flags": p["emulator_flags"], "notes": p["notes"],
        "warning": "xt_owner availability and netd/chain persistence across reboot are unverified; "
                   "root/system UIDs bypass owner match; not a security boundary.",
    }


# ----- verification: real app-UID traffic + owner-match counters -----
# The `su <appuid>` path is unusable on the userdebug image (AOSP debug su exec
# semantics + missing inet supplementary groups). Instead we launch a real app
# in each secondary user via monkey and read the bh_out rule packet/byte counters.
import re  # noqa: E402  (mid-file import keeps the feature in one append block)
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
    adb.shell(f"am start-user {user_id}", timeout=30)
    adb.shell(f"pm install-existing --user {user_id} {package}", timeout=40)
    adb.shell(f"pm install-existing --user {user_id} com.android.chrome", timeout=40)
    adb.shell(f"am switch-user {user_id}", timeout=30)
    time.sleep(2)
    adb.shell(f"am force-stop --user {user_id} {package}", timeout=20)
    adb.shell(f"am start --user {user_id} -a android.intent.action.VIEW "
              f"-d https://example.com/ -p com.android.chrome", timeout=25)
    adb.shell(f"monkey -p {package} -c android.intent.category.LAUNCHER 1", timeout=30)
    time.sleep(wait_s)
    adb.shell(f"monkey -p {package} -c android.intent.category.LAUNCHER 1", timeout=30)
    time.sleep(max(3, wait_s // 2))


def verify(adb: Adb, off_uid: int, sib_uid: int | None = None,
           package: str = "com.android.settings", wait_s: int = 7) -> dict[str, Any]:
    """Prove offline-container block + sibling allow using real app-UID counters.

    off_uid/sib_uid are Android secondary-user ids (e.g. 10, 11). The offline user
    gets REJECT owner rules; an optional sibling gets RETURN accounting rules so its
    allowed app traffic is counted without being rejected. Monkey-launched apps
    generate the traffic; `iptables -L bh_out -v -x` counters are the evidence.
    """
    off_a, off_b = user_app_uid_range(off_uid)
    off_ia, off_ib = isolated_uid_range(off_uid)
    v4 = "iptables"
    setup = [
        f"{v4} -N {CHAIN} 2>/dev/null; {v4} -C OUTPUT -j {CHAIN} 2>/dev/null || {v4} -I OUTPUT -j {CHAIN}",
        f"{v4} -F {CHAIN}",
        f"{v4} -A {CHAIN} -m owner --uid-owner {off_a}-{off_b} -j REJECT",
        f"{v4} -A {CHAIN} -m owner --uid-owner {off_ia}-{off_ib} -j REJECT",
    ]
    sib_a = sib_b = sib_ia = sib_ib = None
    if sib_uid is not None:
        sib_a, sib_b = user_app_uid_range(sib_uid)
        sib_ia, sib_ib = isolated_uid_range(sib_uid)
        setup += [
            f"{v4} -A {CHAIN} -m owner --uid-owner {sib_a}-{sib_b} -j RETURN",
            f"{v4} -A {CHAIN} -m owner --uid-owner {sib_ia}-{sib_ib} -j RETURN",
        ]
    adb.shell(" ; ".join(setup), timeout=60)

    _monkey_launch(adb, off_uid, package, wait_s)
    if sib_uid is not None:
        _monkey_launch(adb, sib_uid, package, wait_s)
    adb.shell("am switch-user 0", timeout=30)
    time.sleep(1)

    raw = counters(adb)  # verbose -L bh_out -v -x -n packet/byte counters (v4)
    counts = parse_counters(raw)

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
        # Sibling ranges have only RETURN accounting (never REJECT); traffic counted
        # on RETURN means real sibling app packets traversed bh_out and were allowed.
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
    lines += ["", "iptables -L bh_out -v -x -n:", raw.strip() or "(empty)"]
    return {
        "ok": bool(ok), "verified": bool(ok), "offline_uid": off_uid, "sibling_uid": sib_uid,
        "off_reject_pkts": off_reject_pkts, "off_blocked": off_blocked,
        "sib_return_pkts": sib_return_pkts, "sib_allowed": sib_allowed,
        "package": package, "chain": CHAIN, "iptables_v": raw,
        "human": "\n".join(lines),
    }


def confirm_offline(adb: Adb, uid: int) -> tuple[bool, str]:
    """Fail-closed check: is the offline REJECT profile actually installed for uid?

    Reads the live ruleset, not desired state. After a cold reboot the runtime
    iptables state is gone, so this returns False until reconcile/ws-up re-applies.
    """
    lo, hi = user_app_uid_range(uid)
    _, out, _ = adb.shell(
        f"iptables -S {CHAIN} 2>/dev/null; iptables -S OUTPUT 2>/dev/null", timeout=30)
    rules = out or ""
    jump = (f"OUTPUT -j {CHAIN}") in rules
    reject = (f"--uid-owner {lo}-{hi}" in rules) and ("-j REJECT" in rules)
    return (jump and reject), f"jump={jump} reject_owner_rule={reject} range={lo}-{hi}"


def reconcile_offline(adb: Adb, offline_uids: list[int]) -> dict[str, Any]:
    """Idempotently (re)create bh_out and install offline REJECT rules for all uids.

    One flush + rebuild for v4 and v6 so multiple containers do not flush each other.
    This is the post-boot / `ws up` re-apply path; safe to run when rules already exist.
    """
    uids = sorted({int(u) for u in offline_uids if u is not None})
    lines: list[str] = []
    for ipt in ("iptables", "ip6tables"):
        lines.append(f"{ipt} -N {CHAIN} 2>/dev/null; "
                     f"{ipt} -C OUTPUT -j {CHAIN} 2>/dev/null || {ipt} -I OUTPUT -j {CHAIN}")
        lines.append(f"{ipt} -F {CHAIN}")
        for uid in uids:
            a, b = user_app_uid_range(uid)
            ia, ib = isolated_uid_range(uid)
            lines.append(f"{ipt} -A {CHAIN} -m owner --uid-owner {a}-{b} -j REJECT")
            lines.append(f"{ipt} -A {CHAIN} -m owner --uid-owner {ia}-{ib} -j REJECT")
    rc, out, err = adb.shell(" ; ".join(lines), timeout=90)
    return {"ok": rc == 0, "uids": uids, "rc": rc,
            "output": ((out or "") + "\n" + (err or "")).strip(), "chain": status(adb)}


def reconcile_from_state(adb: Adb, serial: str) -> dict[str, Any]:
    """Re-apply offline rules for every state.json container with network=offline."""
    from . import state as _state  # local import keeps any future cycle away
    st = _state.load()
    dev = (st.get("devices", {}) or {}).get(serial, {}) or {}
    users = dev.get("users", {}) or {}
    uids = [int(k) for k, v in users.items()
            if str((v or {}).get("network", "")).lower() == "offline" and str(k).isdigit()]
    res = reconcile_offline(adb, uids)
    res["serial"] = serial
    res["source"] = "state.json offline profiles"
    return res
