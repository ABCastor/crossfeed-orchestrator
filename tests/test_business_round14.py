"""Round 14 business rules, starting with BR-QUOTA-008 (a plan reset is announced once).

Nothing here reaches a provider, the relay or a reset claim: readings are fixtures and state is a temp folder.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import api_usage
import fleetctl
import panel_prefs
from tests.test_business_round12c import NOW, grant, runtime

SHAPE = {"kind", "id", "pool", "window", "title", "body"}


def policy(mode):
    return {"limit_policy": {"mode": mode, "min_hours": 12}}


def window(name="weekly", used=55.0, reset_at="2026-12-01T13:00:00Z", held=0, title="Weekly", scope=None):
    # The limit row shape of the live glance (fleetctl glance --json, 29 Nov 2026): no raw_used_percent key.
    return {"kind": "window", "minutes": 10080, "name": name, "reset_at": reset_at, "resets": "Tue 1 Dec 14:00",
            "resets_held": held, "scope": scope, "spend_down": False, "state": "healthy", "title": title,
            "used_percent": used, "pace": {"status": "surplus", "used_percent": float(used), "words": "15% surplus"}}


def claude(weekly, fable=None):
    limits = [weekly] + ([fable] if fable else [])
    return {"pool": "claude", "name": "Claude", "label": "Claude", "limits": limits}


class PlanResetNoticeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def notices(self, pools, at, mode="notify"):
        return fleetctl.plan_reset_notices(pools, self.state, at, policy(mode))

    # BR-QUOTA-008
    def test_a_natural_reset_is_one_entry_in_the_contract_shape(self):
        before = NOW - dt.timedelta(hours=2)
        reset_at = fleetctl.iso(NOW - dt.timedelta(hours=1))
        self.assertEqual(self.notices([claude(window(used=80, reset_at=reset_at))], before), [])
        found = self.notices([claude(window(used=0, reset_at=fleetctl.iso(NOW + dt.timedelta(days=7))))], NOW)
        self.assertEqual(found, [{"kind": "plan_reset", "id": f"claude:weekly:{reset_at}", "pool": "claude",
                                  "window": "weekly", "title": "Claude weekly reset", "body": "0% used"}])
        self.assertEqual(set(found[0]), SHAPE)

    def test_an_id_is_found_once_rides_an_hour_and_is_kept_fourteen_days(self):
        reset_at = fleetctl.iso(NOW - dt.timedelta(minutes=30))
        later = fleetctl.iso(NOW + dt.timedelta(days=7))
        self.notices([claude(window(used=80, reset_at=reset_at))], NOW - dt.timedelta(hours=1))
        first = self.notices([claude(window(used=0, reset_at=later))], NOW)
        again = self.notices([claude(window(used=0, reset_at=later))], NOW + dt.timedelta(minutes=5))
        self.assertEqual(first, again)                       # the same id, never a second entry
        self.assertEqual(len(first), 1)
        self.assertEqual(self.notices([claude(window(used=1, reset_at=later))], NOW + dt.timedelta(minutes=61)), [])
        saved = json.loads((self.state / fleetctl.PLAN_RESET_FILE).read_text())
        self.assertIn(first[0]["id"], saved["found"])
        # A restart that lost the last reading (another process, the same state) does not find it again.
        (self.state / fleetctl.PLAN_RESET_FILE).write_text(json.dumps({"windows": {"claude/weekly": {
            "used": 80, "reset_at": reset_at, "held": 0}}, "found": saved["found"]}))
        self.assertEqual(self.notices([claude(window(used=0, reset_at=later))], NOW + dt.timedelta(hours=2)), [])
        self.notices([claude(window(used=0, reset_at=later))], NOW + dt.timedelta(days=15))
        self.assertEqual(json.loads((self.state / fleetctl.PLAN_RESET_FILE).read_text())["found"], {})

    def test_a_used_held_reset_is_a_reset(self):
        reset_at = fleetctl.iso(NOW + dt.timedelta(days=2))
        self.notices([claude(window(used=96, reset_at=reset_at, held=1))], NOW - dt.timedelta(minutes=10))
        found = self.notices([claude(window(used=0, reset_at=fleetctl.iso(NOW + dt.timedelta(days=7)), held=0))], NOW)
        self.assertEqual([(n["id"], n["title"], n["body"]) for n in found],
                         [(f"claude:weekly:{reset_at}", "Claude weekly reset", "0% used")])

    def test_a_drop_before_the_reset_time_without_a_used_reset_is_not_a_reset(self):
        # control: the probe sees the same drop as a reset once the reset time has passed
        reset_at = NOW + dt.timedelta(hours=3)
        self.notices([claude(window(used=40, reset_at=fleetctl.iso(reset_at)))], NOW - dt.timedelta(minutes=10))
        self.assertEqual(self.notices([claude(window(used=30, reset_at=fleetctl.iso(reset_at)))], NOW), [])
        self.assertEqual(len(self.notices([claude(window(used=0, reset_at=fleetctl.iso(reset_at + dt.timedelta(hours=5))))],
                                          reset_at + dt.timedelta(minutes=1))), 1)

    def test_an_unused_window_that_rolls_over_says_nothing(self):
        reset_at = fleetctl.iso(NOW - dt.timedelta(hours=1))
        self.notices([claude(window(used=0, reset_at=reset_at))], NOW - dt.timedelta(hours=2))
        self.assertEqual(self.notices([claude(window(used=0, reset_at=fleetctl.iso(NOW + dt.timedelta(days=7))))], NOW), [])

    def test_quiet_has_no_entries_and_leaving_quiet_announces_no_old_reset(self):
        reset_at = fleetctl.iso(NOW - dt.timedelta(minutes=30))
        later = fleetctl.iso(NOW + dt.timedelta(days=7))
        self.notices([claude(window(used=80, reset_at=reset_at))], NOW - dt.timedelta(hours=1), "quiet")
        self.assertEqual(self.notices([claude(window(used=0, reset_at=later))], NOW, "quiet"), [])
        self.assertEqual(self.notices([claude(window(used=0, reset_at=later))], NOW + dt.timedelta(hours=2), "notify"), [])

    def test_notify_and_auto_both_announce(self):
        for mode in ("notify", "auto"):
            with self.subTest(mode=mode):
                (self.state / fleetctl.PLAN_RESET_FILE).unlink(missing_ok=True)
                reset_at = fleetctl.iso(NOW - dt.timedelta(minutes=30))
                self.notices([claude(window(used=50, reset_at=reset_at))], NOW - dt.timedelta(hours=1), mode)
                self.assertEqual(len(self.notices([claude(window(used=0, reset_at=fleetctl.iso(NOW + dt.timedelta(days=7))))], NOW, mode)), 1)

    def test_the_scoped_window_of_the_live_glance_is_its_own_entry(self):
        # The live glance shape: Claude's weekly window and the Fable-scoped weekly with one reset held.
        weekly_at, fable_at = "2026-11-28T11:00:00Z", "2026-11-28T10:59:59Z"
        self.notices([claude(window(used=55, reset_at=weekly_at),
                             window("claude-weekly-scoped-fable", used=10, reset_at=fable_at, held=1, scope="Fable only"))],
                     NOW - dt.timedelta(hours=2))
        found = self.notices([claude(window(used=0, reset_at="2026-12-05T11:00:00Z"),
                                     window("claude-weekly-scoped-fable", used=0, reset_at="2026-12-05T10:59:59Z", held=1,
                                            scope="Fable only"))], NOW)
        self.assertEqual([(n["id"], n["title"]) for n in found],
                         [(f"claude:weekly:{weekly_at}", "Claude weekly reset"),
                          (f"claude:claude-weekly-scoped-fable:{fable_at}", "Claude fable weekly reset")])

    def test_without_a_state_folder_nothing_is_found(self):
        self.assertEqual(fleetctl.plan_reset_notices([claude(window())], None, NOW, policy("notify")), [])


class GlancePlanResetTests(unittest.TestCase):
    def setUp(self):
        self.roster = json.loads((ROOT / "examples" / "access-overlay.example.json").read_text())
        self.roster.pop("provider_sources", None)
        self.roster.pop("chatgpt_gateway", None)
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def glance(self, state, at, mode="notify"):
        with mock.patch.object(fleetctl, "utc_now", return_value=at):
            overview = fleetctl.fleet_overview(self.roster, state, self.dir, at)
            return fleetctl.glance_payload(self.dir / "o.json", self.roster, overview, "claude", self.dir, prefs=policy(mode))

    # BR-QUOTA-008
    def test_the_glance_carries_the_reset_beside_the_other_notices(self):
        before = runtime(70, [], reset_days=1)
        self.assertEqual([n for n in self.glance(before, NOW)["notices"] if n["kind"] == "plan_reset"], [])
        after_at = NOW + dt.timedelta(days=1, minutes=10)
        after = runtime(0, [], reset_days=1)
        after["quota_snapshots"]["claude"]["windows"]["weekly"]["reset_at"] = fleetctl.iso(after_at + dt.timedelta(days=7))
        after["quota_snapshots"]["claude"]["observed_at"] = fleetctl.iso(after_at - dt.timedelta(minutes=1))
        found = [n for n in self.glance(after, after_at)["notices"] if n["kind"] == "plan_reset"]
        self.assertEqual(len(found), 1, found)
        self.assertEqual((found[0]["title"], found[0]["body"]), ("Claude weekly reset", "0% used"))
        self.assertEqual(set(found[0]), SHAPE)


if __name__ == "__main__":
    unittest.main()
