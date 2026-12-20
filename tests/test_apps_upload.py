"""Tests for APK upload/install-to-container logic using a mock adb (no device)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bulkhead.core import apps


class FakeAdb:
    """Records install/shell calls and returns scripted shell responses."""
    def __init__(self, shell_responses=None, install_rc=0, install_out="Success"):
        self.calls: list[str] = []
        self.install_calls: list[list[str]] = []
        self._responses = list(shell_responses or [])
        self._install_rc = install_rc
        self._install_out = install_out

    def install(self, apk_path: str, timeout: int = 300):
        self.install_calls.append(["install", "-r", apk_path])
        return self._install_rc, self._install_out, ""

    def shell(self, cmd: str, timeout: int = 60):
        self.calls.append(cmd)
        if self._responses:
            return self._responses.pop(0)
        return 0, "", ""


class ApkUploadTests(unittest.TestCase):
    def test_missing_apk_raises(self):
        adb = FakeAdb()
        with self.assertRaises(apps.AppsError):
            apps.add_app(adb, 10, "/no/such/app.apk")

    def test_install_then_enable_in_secondary_user(self):
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "demo.apk"
            apk.write_bytes(b"not-a-real-apk-but-exists")
            old_pkgs = "package:com.existing\n"
            new_pkgs = "package:com.existing\npackage:com.newapp\n"
            adb = FakeAdb(shell_responses=[
                (0, old_pkgs, ""),                 # pm list packages -3 (before)
                (0, new_pkgs, ""),                 # pm list packages -3 (after install)
                (0, "Package com.newapp installed for user: 10", ""),  # install-existing
            ])
            res = apps.add_app(adb, 10, str(apk))

            self.assertTrue(res["ok"], res)
            self.assertEqual(res["new_packages"], ["com.newapp"])
            # adb install -r was invoked with the host APK path.
            self.assertTrue(any(c[:2] == ["install", "-r"] for c in adb.install_calls))
            # The new package is enabled for the secondary android user id 10.
            self.assertTrue(
                any("pm install-existing --user 10 com.newapp" in c for c in adb.calls),
                adb.calls,
            )
            self.assertEqual(res["enabled_for_user"], "10")

    def test_owner_user_skips_install_existing(self):
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "owner.apk"
            apk.write_bytes(b"x")
            pkgs_before = "package:com.a\n"
            pkgs_after = "package:com.a\npackage:com.ownerapp\n"
            adb = FakeAdb(shell_responses=[
                (0, pkgs_before, ""),
                (0, pkgs_after, ""),
            ])
            res = apps.add_app(adb, 0, str(apk))
            self.assertTrue(res["ok"])
            self.assertEqual(res["new_packages"], ["com.ownerapp"])
            # No install-existing for owner user 0.
            self.assertFalse(any("install-existing" in c for c in adb.calls))


if __name__ == "__main__":
    unittest.main()
