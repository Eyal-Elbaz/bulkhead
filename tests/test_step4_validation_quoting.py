"""Regression tests for Step 4: container/package validation and shlex.quote in adb shell."""
from __future__ import annotations

import argparse
import unittest
from unittest.mock import patch

from bulkhead import cli, rpc
from bulkhead.core import container


class TestStep4ValidationAndQuoting(unittest.TestCase):
    def test_invalid_container_name_rejected_at_cli_and_rpc(self):
        for bad in ("", "BadCaps", "-leading", "a;rm -rf /", "x" * 33, "a b"):
            args = argparse.Namespace(target=bad, ephemeral=False, net="direct", serial="emulator-5554")
            with self.assertRaises(ValueError):
                cli.h_create(args, {})
            with self.assertRaises(ValueError):
                rpc._dispatch("create", {"target": bad}, {})

    def test_invalid_package_name_rejected_at_cli_and_rpc(self):
        for bad in ("", "not_a_pkg", "com.example;id", "com..foo", "1bad.pkg"):
            args = argparse.Namespace(target="demo", package=bad, rm=False, serial="emulator-5554")
            with self.assertRaises(ValueError):
                cli.h_run(args, {})
            with self.assertRaises(ValueError):
                rpc._dispatch("run", {"target": "demo", "package": bad}, {})

    def test_adb_shell_quotes_arguments(self):
        cmds = []

        class FakeAdb:
            def shell(self, cmd, timeout=60):
                cmds.append(cmd)
                return 0, "Success: created user id 10\n", ""

        # Even if a value with spaces/metacharacters reaches container helpers, it must be shlex.quoted
        container.install_existing(FakeAdb(), 10, "com.example;id")
        self.assertTrue(any("'com.example;id'" in c for c in cmds))

        cmds.clear()
        container.create_user(FakeAdb(), "a b")
        self.assertTrue(any("'bh-a b'" in c for c in cmds))


if __name__ == "__main__":
    unittest.main()
