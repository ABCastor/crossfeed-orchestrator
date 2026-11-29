"""Round 14 business rules: BR-QUOTA-008 (a plan reset is announced once), BR-API-003 (Crossfeed Chat is a
subscription, not an API), BR-API-001 (the typed monthly budget) and GPT-6 Pro by its name.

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
import chatgpt_catalog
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


CHAT_LANE = {"lane_id": "chatgpt:latest-pro", "quota_pool": "chatgpt-work", "harness": "chatgpt-chat",
             "auth": {"kind": "subscription-relay"}}
ROSTER = {"quota_pools": {"chatgpt-work": {"billing": "Included subscription relay; owner accepted account risk",
                                           "plan": {"name": "Owner ChatGPT subscription (Chat mode)", "limit": "none-known"}},
                          "gemini-metered": {"plan": {"billing": "per-token"}},
                          "chat-two": {}},
          "lanes": [CHAT_LANE, {**CHAT_LANE, "lane_id": "second:pro", "quota_pool": "chat-two"},
                    {"lane_id": "gm", "quota_pool": "gemini-metered"}]}


class ChatIsASubscriptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        day = lambda back: fleetctl.iso(NOW - dt.timedelta(days=back))
        (self.state / "runs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            {"ended_at": day(0), "quota_pool": "chatgpt-work", "selector": "chatgpt:latest-pro", "lane_id": "chatgpt:latest-pro"},
            {"ended_at": day(0), "quota_pool": "chatgpt-work", "selector": "chatgpt:latest-high"},
            {"ended_at": day(3), "quota_pool": "chatgpt-work", "selector": "chatgpt:latest-pro"},
            {"ended_at": day(0), "quota_pool": "gemini-metered", "model": "gemini-flash", "cost": {"estimated_usd": 0.4}})))

    def glance_rows(self):
        api_usage.refresh(self.state, ROSTER, {}, force=True, now=NOW)
        rows = [{"pool": "chatgpt-work"}, {"pool": "gemini-metered"}]
        api_usage.attach(rows, self.state, {"chatgpt-work": 50, "gemini-metered": 20}, now=NOW)
        return {row["pool"]: row for row in rows}

    # BR-API-003
    def test_the_relay_is_no_api_pool_and_its_row_carries_no_money(self):
        self.assertEqual(api_usage.api_pools(ROSTER), ["gemini-metered"])
        self.assertEqual(api_usage.relay_pools(ROSTER), ["chatgpt-work", "chat-two"])   # an added relay too
        chat = self.glance_rows()["chatgpt-work"]
        self.assertNotIn("api", chat)                                  # no spend, no budget, no API grouping
        self.assertEqual(chat["runs"]["today"], 2)
        self.assertEqual(len(chat["runs"]["days"]), 14)
        self.assertEqual(chat["runs"]["days"][-4:], [1, 0, 0, 2])
        self.assertNotIn("chatgpt-work", panel_prefs.normalize({"budgets": {"chatgpt-work": 50}})["budgets"])

    def test_control_an_api_pool_still_carries_its_spend_and_budget(self):
        gemini = self.glance_rows()["gemini-metered"]
        self.assertEqual(gemini["api"]["spend"]["today_usd"], 0.4)
        self.assertEqual(gemini["api"]["budget"], {"monthly_usd": 20, "source": "operator"})
        self.assertNotIn("runs", gemini)

    def test_an_old_cache_block_never_reaches_the_relay_row(self):
        (self.state / api_usage.CACHE).write_text(json.dumps({"schema": api_usage.SCHEMA, "generated_at": fleetctl.iso(NOW),
                                                             "pools": {"chatgpt-work": {"spend": {"month_usd": 0}}}}))
        rows = [{"pool": "chatgpt-work"}]
        api_usage.attach(rows, self.state, {}, now=NOW)
        self.assertNotIn("api", rows[0])

    def test_the_relay_plan_reads_as_a_subscription(self):
        plan = fleetctl.pool_plan(ROSTER["quota_pools"]["chatgpt-work"], None)
        self.assertEqual((plan["billing"], plan["price"]), ("subscription", None))
        self.assertEqual(fleetctl.pool_plan({"plan": {"name": "x"}}, None)["billing"], None)   # control: nothing invented


class ProNameTests(unittest.TestCase):
    def lane(self, level, row="GPT-6"):
        return {"model": f"chatgpt:latest-{level}", "lanes": [{"harness": "chatgpt-chat", "worker_row": row, "worker_level": level}]}

    def test_the_pro_level_reads_by_its_real_picker_name(self):
        self.assertEqual(fleetctl.chat_row_name(self.lane("pro")), "GPT-6 Pro")
        self.assertEqual(fleetctl.chat_row_name(self.lane("pro", "Latest")), "GPT-6 Pro")
        self.assertEqual(fleetctl.chat_row_name(self.lane("pro", "GPT-5.6 Sol")), "GPT-5.6 Sol Pro")
        self.assertEqual(fleetctl.chat_row_name(self.lane("xhigh")), "GPT-6 · Extra High")

    def test_the_strongest_level_comes_first(self):
        levels = ["high", "instant", "medium", "xhigh", "pro"]
        models = [self.lane(level) for level in levels] + [{"model": "chatgpt:media-unattended", "lanes": []}]
        rows = [{"name": fleetctl.chat_row_name(model) or "ChatGPT media"} for model in models]
        self.assertEqual([row["name"] for row in fleetctl.strongest_chat_first(rows, models)],
                         ["GPT-6 Pro", "GPT-6 · Extra High", "GPT-6 · High", "GPT-6 · Medium", "GPT-6 · Instant", "ChatGPT media"])

    def test_gpt_6_pro_is_graded_as_artificial_analysis_grades_chatgpt_pro(self):
        self.assertEqual(chatgpt_catalog.benchmark_cell("GPT-6", "pro"), ("gpt-6-astra", "max"))
        self.assertEqual(chatgpt_catalog.benchmark_cell("GPT-6", "high"), ("gpt-6-sol", "high"))   # Sol stays Sol


class TypedBudgetTests(unittest.TestCase):
    # BR-API-001
    def test_a_budget_is_above_zero_up_to_100000_with_two_decimals_at_most(self):
        for good, kept in ((0.01, 0.01), (49.99, 49.99), (20, 20), (100000, 100000), (7.5, 7.5)):
            self.assertEqual(panel_prefs.budget_amount(good), kept, good)
        for bad in (0, -1, 100000.01, 12.345, float("nan"), float("inf"), "20", True, None):
            self.assertIsNone(panel_prefs.budget_amount(bad), bad)
        doc = panel_prefs.normalize({"budgets": {"gemini-metered": 12.345, "openrouter-free": 100000}})
        self.assertEqual(doc["budgets"], {"openrouter-free": 100000})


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
