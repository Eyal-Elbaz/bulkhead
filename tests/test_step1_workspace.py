"""Regression tests for Step 1: strict workspace targeting and AVD verification."""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bulkhead import cli
from bulkhead.core import workspace
from bulkhead.core.adb import AdbError


class TestWorkspaceTargeting(unittest.TestCase):
    def test_resolve_serial_with_port_does_not_fallback_to_other_device(self):
        with patch.object(workspace, "list_devices", return_value=[("emulator-5554", "device")]):
            with self.assertRaises(AdbError):
                workspace.resolve_serial("adb", port=5556)

    def test_cli_resolve_errors_on_unknown_workspace(self):
        cfg = {"workspaces": {"re-lab": {"avd": "wa-lab", "console_port": 5554}}}
        args = argparse.Namespace(serial=None)
        with patch.object(cli, "find_adb", return_value="adb"):
            with self.assertRaises(AdbError):
                cli.resolve(args, cfg, "nonexistent-ws")

    def test_cli_resolve_verifies_avd_name_via_emu_avd_name(self):
        cfg = {"workspaces": {"re-lab": {"avd": "wa-lab", "console_port": 5554}}}
        args = argparse.Namespace(serial=None)

        class FakeAdb:
            def __init__(self, path, serial=None):
                self.path = path
                self.serial = serial

            def run(self, argv, timeout=15):
                if argv == ["emu", "avd", "name"]:
                    return 0, "wrong-avd\nOK", ""
                return 0, "", ""

        with patch.object(cli, "find_adb", return_value="adb"), \
             patch.object(workspace, "list_devices", return_value=[("emulator-5554", "device")]), \
             patch.object(cli, "Adb", FakeAdb):
            with self.assertRaises(AdbError):
                cli.resolve(args, cfg, "re-lab")

    def test_ws_up_errors_on_unknown_workspace(self):
        cfg = {"workspaces": {"re-lab": {"avd": "wa-lab", "console_port": 5554}}}
        args = argparse.Namespace(ws_action="up", ws_name="unknown-ws", wait=False)
        with self.assertRaises(AdbError):
            cli.h_ws(args, cfg)

    def test_ws_up_can_launch_installed_avd_without_workspace_config(self):
        args = argparse.Namespace(ws_action="up", ws_name="pixel", wait=False, visible=True)
        with patch.object(cli, "find_emulator", return_value="/sdk/emulator"), \
             patch.object(workspace, "list_avds", return_value=["pixel"]), \
             patch.object(workspace, "available_emulator_port", return_value=5556) as port, \
             patch.object(workspace, "launch_detached", return_value={"pid": 42}) as launch:
            result, _ = cli.h_ws(args, {})
        self.assertEqual(result["pid"], 42)
        port.assert_called_once_with(set())
        launch.assert_called_once_with(
            "pixel", 5556, Path.home() / "android-lab" / "artifacts" / "emulator-bulkhead-pixel.log",
            emu_path="/sdk/emulator", headless=False,
        )

    def test_launch_detached_omits_headless_flag_for_visible_gui(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(workspace, "find_emulator", return_value="/sdk/emulator"), \
             patch.object(workspace.subprocess, "Popen", return_value=SimpleNamespace(pid=42)) as popen:
            workspace.launch_detached("pixel", 5554, Path(tmp) / "emulator.log", headless=False)
        args = popen.call_args.args[0]
        self.assertIn("-avd", args)
        self.assertNotIn("-no-window", args)


if __name__ == "__main__":
    unittest.main()
