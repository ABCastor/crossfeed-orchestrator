"""BR-QUOTA-013: a held limit reset is never lost unseen. Synthetic data only."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from scripts import fleetctl

NOW = dt.datetime(2026, 12, 11, 9, 0, tzinfo=dt.timezone.utc)
NOTIFY = {"limit_policy": {"mode": "notify"}}


def pool(expires="2027-03-09T07:59:00Z", left=1, total=1, key="claude-weekly", stale=False):
    return {"pool": "claude", "name": "Claude", "reading_stale": stale,
            "limits": [{"name": key, "title": "Weekly", "kind": "window"}],
            "limit_resets": [{"key": key, "clears": [key], "left": left, "total": total, "expires_at": expires}]}


class HeldResetNoticeTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def run_at(self, pools, now=NOW, prefs=NOTIFY):
        return fleetctl.held_reset_notices(pools, self.dir, now, prefs)

    def test_resets_held_before_this_version_are_baseline_not_news(self):
        self.assertEqual(self.run_at([pool()]), [])

    def test_a_new_grant_is_announced_for_an_hour_then_dropped(self):
        self.run_at([])                                    # the record exists: later grants are news
        found = self.run_at([pool()])
        self.assertEqual([n["title"] for n in found], ["New Claude weekly reset"])
        self.assertTrue(found[0]["id"].startswith("new|"))
        self.assertEqual(self.run_at([pool()], NOW + dt.timedelta(minutes=59))[0]["id"], found[0]["id"])
        self.assertEqual(self.run_at([pool()], NOW + dt.timedelta(hours=2)), [])

    def test_a_second_grant_with_the_same_handle_is_new(self):
        self.run_at([])
        self.run_at([pool()])
        later = self.run_at([pool(left=2, total=2)], NOW + dt.timedelta(hours=3))
        self.assertEqual([n["id"].split("|")[0] for n in later], ["new"])

    def test_one_about_to_expire_unused_is_warned_until_it_expires(self):
        soon = (NOW + dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        warned = self.run_at([pool(expires=soon)])
        self.assertEqual([n["id"].split("|")[0] for n in warned], ["expiring"])
        self.assertIn("unused", warned[0]["body"])
        self.assertEqual(self.run_at([pool(expires=soon)], NOW + dt.timedelta(days=4)), [])   # expired: nothing to save
        self.assertEqual(self.run_at([pool(expires=soon, left=0)]), [])                        # used: nothing to warn

    def test_quiet_records_but_says_nothing_and_a_stale_reading_is_skipped(self):
        self.run_at([])
        self.assertEqual(self.run_at([pool()], prefs={"limit_policy": {"mode": "quiet"}}), [])
        self.assertEqual(self.run_at([pool()]), [])        # found under quiet is not replayed on leaving quiet
        self.assertEqual(self.run_at([pool(key="other", stale=True)]), [])
        self.assertEqual(json.loads((self.dir / fleetctl.HELD_RESET_FILE).read_text())["seen"].keys().__len__(), 1)


if __name__ == "__main__":
    unittest.main()
