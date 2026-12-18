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
        pkg = spec.split(":", 1)[1].strip()
        if not pkg:
            raise AppsError("installed: requires a package name")
        return {"source": "installed", **container.install_existing(adb, uid, pkg)}

    if spec.lower().endswith(".apk"):
        p = Path(spec).expanduser()
        if not p.exists():
            raise AppsError(f"apk not found: {spec}")
        rc, out, err = adb.install(str(p))
        return {
            "source": "apk", "path": str(p), "uid": uid, "rc": rc,
            "output": (out + "\n" + err).strip(),
            "note": "APK installed for the workspace owner; enable it in this container with "
                    "`bulkhead add-app <ws>/<container> installed:<package>` once the package name is known.",
        }

    # Bare package name -> treat as already-installed system/owner package.
    return {"source": "installed", **container.install_existing(adb, uid, spec)}
