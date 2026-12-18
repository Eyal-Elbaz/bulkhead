"""Stdlib unittest parser/rule tests over REAL captured adb output (tests/fixtures)."""
from __future__ import annotations

import unittest
from pathlib import Path

from bulkhead.core import container, network

FIX = Path(__file__).resolve().parent / "fixtures"


def fx(name: str) -> str:
    return (FIX / name).read_text(errors="replace")


class TestUserParsers(unittest.TestCase):
    def test_parse_users_two(self):
        users = container.parse_users(fx("pm_list_users.txt"))
        self.assertEqual(len(users), 2)
        owner, secondary = users[0], users[1]
        self.assertEqual(owner["id"], 0)
        self.assertEqual(owner["name"], "Owner")
        self.assertEqual(owner["kind"], "owner")
        self.assertTrue(owner["running"])
        self.assertEqual(secondary["id"], 10)
        self.assertEqual(secondary["name"], "bh-spike")
        self.assertEqual(secondary["kind"], "container")
        self.assertFalse(secondary["running"])

    def test_parse_running_container_line(self):
        users = container.parse_users("\tUserInfo{13:bh-demo:400} running\n")
        self.assertEqual(len(users), 1)
        u = users[0]
        self.assertEqual(u["id"], 13)
        self.assertEqual(u["name"], "bh-demo")
        self.assertTrue(u["running"])
        self.assertEqual(u["kind"], "container")

    def test_created_user_id(self):
        m = container._CREATED_RE.search(fx("pm_create_user.txt"))
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "10")

    def test_package_list(self):
        pkgs = container.parse_packages(fx("pm_list_packages_user.txt"))
        self.assertIn("com.android.settings", pkgs)
        self.assertIn("com.google.android.gms", pkgs)
        self.assertEqual(len(pkgs), 5)

    def test_simple_fixtures_present(self):
        self.assertIn("4", fx("pm_get_max_users.txt"))
        self.assertEqual(fx("am_get_current_user.txt").strip(), "10")
        self.assertEqual(fx("am_get_started_user_state.txt").strip(), "RUNNING_UNLOCKED")
        self.assertIn("uid=0(root)", fx("id_root.txt"))


class TestNetworkRules(unittest.TestCase):
    def test_uid_ranges_match_observed(self):
        # Observed GMS uid 1010143 for Android user 10 must fall in the app range.
        lo, hi = network.user_app_uid_range(10)
        self.assertEqual((lo, hi), (1_010_000, 1_019_999))
        self.assertTrue(lo <= 1_010_143 <= hi)
        ilo, ihi = network.isolated_uid_range(10)
        self.assertEqual((ilo, ihi), (1_090_000, 1_099_999))

    def test_offline_plan_rejects_ranges_v4_v6(self):
        p = network.plan(10, "offline")
        script = "\n".join(p["iptables"])
        self.assertIn(network.CHAIN, script)
        self.assertIn("iptables", script)
        self.assertIn("ip6tables", script)
        self.assertIn("--uid-owner 1010000-1019999", script)
        self.assertIn("--uid-owner 1090000-1099999", script)
        self.assertIn("-j REJECT", script)
        self.assertFalse(p["mutates_device"])

    def test_direct_plan_flushes_without_reject(self):
        p = network.plan(10, "direct")
        script = "\n".join(p["iptables"])
        self.assertIn("-F bh_out", script)
        self.assertNotIn("-j REJECT", script)

    def test_proxy_plan_sets_emulator_flag(self):
        p = network.plan(10, "proxy", host="10.0.2.2", port=8080)
        self.assertTrue(any("-http-proxy http://10.0.2.2:8080" in f for f in p["emulator_flags"]))
        self.assertTrue(p["notes"])


if __name__ == "__main__":
    unittest.main()
