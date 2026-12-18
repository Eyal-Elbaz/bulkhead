"""Host resource measurement and doctor limits. Stdlib only."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from .adb import list_devices


def _meminfo() -> dict[str, int]:
    info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if ":" not in line:
                continue
            key, _, rest = line.partition(":")
            num = rest.strip().split()[0]
            if num.isdigit():
                info[key] = int(num) * 1024  # kB -> bytes
    except OSError:
        pass
    return info


def kvm_ok() -> bool:
    dev = Path("/dev/kvm")
    try:
        return dev.exists() and os.access(dev, os.R_OK) and os.access(dev, os.W_OK)
    except OSError:
        return False


def disk_free_gb(path: str | os.PathLike[str] | None = None) -> float:
    try:
        usage = shutil.disk_usage(str(path or Path.home()))
        return round(usage.free / (1024 ** 3), 1)
    except OSError:
        return 0.0


def compute_limits(cfg: dict[str, Any] | None = None, adb_path: str | None = None) -> dict[str, Any]:
    cfg = cfg or {}
    res = cfg.get("resources", {}) if isinstance(cfg.get("resources"), dict) else {}
    mi = _meminfo()
    total_b = mi.get("MemTotal", 0)
    avail_b = mi.get("MemAvailable", mi.get("MemFree", 0))
    total_mb = total_b // (1024 * 1024)
    avail_mb = avail_b // (1024 * 1024)

    cores = os.cpu_count() or 2
    kvm = kvm_ok()
    disk_gb = disk_free_gb(Path.home())

    avd_ram_mb = int(res.get("avd_ram_mb", 2048) or 2048)
    overhead_mb = 1024
    budget_mb = avd_ram_mb + overhead_mb

    reserve_cfg = res.get("host_reserve_mb", "auto")
    if reserve_cfg in (None, "auto", ""):
        reserve_mb = max(4096, int(total_mb * 0.20))
    else:
        reserve_mb = int(reserve_cfg)

    cap_cfg = res.get("max_parallel_avds", "auto")
    if cap_cfg in (None, "auto", ""):
        by_ram = max(1, (total_mb - reserve_mb) // budget_mb) if total_mb else 1
        by_cpu = max(1, cores // 2)
        max_parallel = max(1, min(by_ram, by_cpu, 3))
    else:
        max_parallel = int(cap_cfg)

    online: list[tuple[str, str]] = []
    if adb_path:
        try:
            online = list_devices(adb_path)
        except Exception:
            online = []

    return {
        "mem_total_mb": total_mb,
        "mem_available_mb": avail_mb,
        "host_reserve_mb": reserve_mb,
        "avd_ram_mb": avd_ram_mb,
        "avd_overhead_mb": overhead_mb,
        "avd_budget_mb": budget_mb,
        "cores": cores,
        "kvm": kvm,
        "disk_free_gb": disk_gb,
        "max_parallel_avds": max_parallel,
        "can_start_avd_now": avail_mb >= budget_mb,
        "online_devices": [{"serial": s, "state": st} for s, st in online],
    }
