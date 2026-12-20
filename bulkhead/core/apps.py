"""App sourcing for a container. v1 supports already-installed packages and local APKs.

F-Droid index verification, clone-from-container and split-APK handling are later phases;
they fail honestly rather than pretending to work.
"""
from __future__ import annotations

from pathlib import Path

from .adb import Adb
from . import container


class AppsError(RuntimeError):
    pass


def add_app(adb: Adb, uid: int | str, spec: str) -> dict:
    spec = (spec or "").strip()
    if not spec:
        raise AppsError("empty app spec")

    if spec.startswith("fdroid:"):
        raise AppsError("F-Droid source is not available in the offline v1 core; "
                        "use `installed:<package>` or a local .apk path.")
    if spec.startswith("clone:"):
        raise AppsError("clone-from-container is not implemented in v1; "
                        "use installed/apk sources.")

    if spec.startswith("installed:"):
        pkg = container.validate_package_name(spec.split(":", 1)[1].strip())
        return {"source": "installed", **container.install_existing(adb, uid, pkg)}

    if spec.lower().endswith(".apk"):
        p = Path(spec).expanduser()
        if not p.exists():
            raise AppsError(f"apk not found: {spec}")

        def _third_party_packages() -> set[str]:
            # `pm list packages -3` is readable by root/shell; one package: per line.
            _, list_out, _ = adb.shell("pm list packages -3", timeout=40)
            names: set[str] = set()
            for line in (list_out or "").splitlines():
                line = line.strip()
                if line.startswith("package:"):
                    names.add(line[len("package:"):].strip())
            return names

        before = _third_party_packages()
        rc, out, err = adb.install(str(p))  # adb install -r <host-apk>
        combined = ((out or "") + "\n" + (err or "")).strip()
        if rc != 0 and "Success" not in combined:
            return {"source": "apk", "path": str(p), "uid": uid, "ok": False,
                    "rc": rc, "output": combined}

        after = _third_party_packages()
        new_packages = sorted(after - before)
        enabled: list[dict] = []
        # adb install makes the APK device-available; enable it in the target
        # secondary user. Owner (android user 0) gets it via the install itself.
        if str(uid) not in ("0", ""):
            for pkg in new_packages:
                r = adb.shell(f"pm install-existing --user {uid} {pkg}", timeout=60)
                enabled.append({"package": pkg, "user": str(uid),
                                "output": ((r[1] or "") + "\n" + (r[2] or "")).strip()})
        return {
            "source": "apk", "path": str(p), "uid": uid, "ok": True, "rc": rc,
            "new_packages": new_packages, "enabled_for_user": str(uid),
            "enable_output": enabled, "output": combined,
            "note": ("installed device-wide; enabled in secondary user "
                     f"{uid}" if str(uid) not in ("0", "") else "installed for owner user 0"),
        }

    # Bare package name -> treat as already-installed system/owner package.
    pkg = container.validate_package_name(spec)
    return {"source": "installed", **container.install_existing(adb, uid, pkg)}
