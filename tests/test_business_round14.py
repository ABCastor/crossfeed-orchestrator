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
import chat_activity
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
        self.notices([claude(window(used=70, reset_at=fleetctl.iso(reset_at)))], NOW - dt.timedelta(minutes=10))
        self.assertEqual(self.notices([claude(window(used=60, reset_at=fleetctl.iso(reset_at)))], NOW), [])
        self.assertEqual(len(self.notices([claude(window(used=0, reset_at=fleetctl.iso(reset_at + dt.timedelta(hours=5))))],
                                          reset_at + dt.timedelta(minutes=1))), 1)

    def test_a_barely_used_window_that_resets_says_nothing(self):
        # A 5-hour window resets several times a day; only a reset after real use is news.
        reset_at = fleetctl.iso(NOW - dt.timedelta(hours=1))
        self.notices([claude(window(used=12, reset_at=reset_at))], NOW - dt.timedelta(hours=2))
        self.assertEqual(self.notices([claude(window(used=0, reset_at=fleetctl.iso(NOW + dt.timedelta(hours=4))))], NOW), [])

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
                             window("claude-weekly-scoped-fable", used=60, reset_at=fable_at, held=1, scope="Fable only"))],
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


class GlanceChatUsageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.pool = "chatgpt-work"
        self.config = {"plan": {"name": "Chat plan", "limit": "none-known"}, "billing": "subscription",
                       "pro_weekly_allowance": 2}
        self.roster = {"quota_pools": {self.pool: self.config}, "lanes": [{**CHAT_LANE,
                       "selector": "chatgpt:latest-pro", "model_key": "chatgpt:latest-pro",
                       "worker_label": "latest-pro", "worker_row": "GPT-6",
                       "worker_level": "pro"}], "chatgpt_gateway": {"lane_template": {"transport": {
                           "api_base": "http://127.0.0.1:4319/v1"}}}}

    def glance(self, prefs=None):
        with (mock.patch.dict("os.environ", {"CROSSFEED_HOME": str(self.state)}),
              mock.patch.object(fleetctl.time, "time", return_value=NOW.timestamp())):
            overview = fleetctl.fleet_overview(self.roster, {}, self.state, NOW, refresh_extras=False)
            result = fleetctl.glance_payload(self.state / "overlay.json", self.roster, overview, None, self.state, prefs=prefs or {})
        return result, next(row for row in result["pools"] if row["pool"] == self.pool)

    # BR-CHAT-STARTS-001: the row consumed by both clients, not the internal reader alone.
    def test_chat_tile_skips_hidden_read_and_restores_two_counts(self):
        now = dt.datetime.now().astimezone()
        (self.state / "chat-starts.json").write_text(json.dumps({
            "version": 1, "since": int(now.timestamp()*1000), "days": {now.date().isoformat(): 3}}))
        (self.state / "studio").mkdir()
        (self.state / "studio/studio-ledger.json").write_text(json.dumps({
            "sources": {}, "finalSeen": {"drive:abcdefghijk": now.isoformat()}}))
        with mock.patch.object(chat_activity, "view", wraps=chat_activity.view) as read:
            _, hidden = self.glance({"hidden_tiles": {self.pool: ["chat-starts"]}})
            read.assert_not_called()
            self.assertEqual(hidden["chat_activity"], {})
            _, visible = self.glance()
            read.assert_called_once()
            self.assertEqual(visible["chat_activity"], {
                "gpt": {"today": 3, "seven_days": 3, "since": now.isoformat(timespec="minutes")},
                "gemini": {"today": 1, "seven_days": 1}})

    # BR-CHAT-USAGE-001
    def test_estimate_reuses_the_local_job_counts_but_never_becomes_a_measured_limit(self):
        stamp = int(NOW.timestamp() * 1000)
        (self.state / "receipts.json").write_text(json.dumps({"version": 1, "receipts": [
            {"request": "job", "label": "latest-pro", "claim_at": stamp, "finish_at": stamp, "outcome": "completed"}]}))
        result, row = self.glance()
        self.assertNotIn("chat_starts", result["route_usage"])
        self.assertEqual((row["runs"]["today"], row["runs"]["last_7d"]), (1, 1))
        gauge, = row["limits"]
        self.assertEqual((gauge["kind"], gauge["name"], gauge["used_count"], gauge["allowance"], gauge["estimated"]),
                         ("count", "gpt6-pro", 1, 200, True))
        self.assertNotIn("reset_at", gauge)
        self.assertFalse(row["measured"])
        self.assertIsNone(row["used_percent"])
        self.assertNotIn("api", row)
        self.config["plan"]["gpt6_pro_weekly_estimate"] = 1
        result, overridden = self.glance()
        self.assertEqual(overridden["limits"][0]["used_percent"], 100)
        self.assertFalse(any(n.get("pool") == self.pool for n in result["notices"]))
        self.assertEqual(self.roster["chatgpt_pro_usage"][self.pool]["allowance"], 2)
        self.config["plan"]["gpt6_pro_weekly_estimate"] = 0
        _, hidden = self.glance()
        self.assertEqual(hidden["limits"], [])
        self.assertEqual(hidden["runs"], row["runs"])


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


from tests.test_selector import quality_row, selector  # noqa: E402  (the selector fixtures)

SELECT_NOW = dt.datetime(2026, 11, 29, 12, tzinfo=dt.timezone.utc)


class ChatFirstRoutingTests(unittest.TestCase):
    """BR-SELECT-013 and BR-SELECT-014 on the selector itself; no relay, no model and no reset is ever reached."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.roster = json.loads((ROOT / "tests/fixtures/access-overlay.test.json").read_text())
        self.roster["policy"]["selector"] = {"allowed_pools_by_role": {"default": ["codex", "claude", "chatgpt-work"]},
                                             "prefer_opus_hard_reasoning": True}
        for pool in ("codex", "claude"):
            self.roster["quota_pools"][pool]["value_capacity"] = {"weekly_usd_equivalent": 50, "source": "test plan"}
        self.roster["quota_pools"]["chatgpt-work"] = {"plan": {"name": "Included Chat", "limit": "none-known"}}
        for level, cell in (("high", ("gpt-6-sol", "high")), ("pro", ("gpt-6-astra", "max"))):
            key = f"chatgpt:latest-{level}"
            self.roster["lanes"].append({
                "lane_id": key, "model_key": key, "selector": key, "harness": "chatgpt-chat", "provider": "chatgpt",
                "quota_pool": "chatgpt-work", "admission_status": "active", "access_status": "verified",
                "roles": ["review", "hard-reasoning", "writing", "research", "implementation"], "allowed_modes": ["read-only"],
                "max_parallel": 1, "worker_level": level, "worker_label": f"latest-{level}", "worker_row": "GPT-6",
                "benchmark_identity": cell[0], "benchmark_effort": cell[1], "gateway_service": "chatgpt"})
            self.roster["effort"][key] = {"levels": {"chatgpt-chat": [level]}, "default": level}
        self.grades(high=.78, pro=.8)
        (self.state / "evidence").mkdir()
        rows = [dict(quality_row(key, level, pass_rate=.8, price=.01), own_cost={pool: {"percent_per_task": .05}})
                for pool, key, level in (("codex", "gpt-6.1-sol", "high"), ("claude", "claude-opus-5-5", "high"))]
        (self.state / "evidence/levels.json").write_text(json.dumps({"rows": rows}))
        self.latency = {}
        for patch in (mock.patch.object(fleetctl, "utc_now", return_value=SELECT_NOW),
                      mock.patch.object(fleetctl.chatgpt_pro, "median_latency",
                                        lambda state, name, now=None: self.latency.get(name)),
                      mock.patch.dict("os.environ", {"FLEET_QUOTA_POLICY": "clock_aware", "FLEET_IGNORE_QUOTA": "0"})):
            patch.start()
            self.addCleanup(patch.stop)

    def grades(self, high, pro):
        self.roster["benchmark_priors"] = {
            "gpt-6-sol": {"high": {"slug": "gpt-6-sol-high", "release_date": "2026-09-22", "read_on": "2026-11-25",
                                   "evaluations": {"terminal_bench_4": high, "lcr": high}, "pricing": {"in": 2, "out": 10}}},
            "gpt-6-astra": {"max": {"slug": "gpt-6-astra-max", "release_date": "2026-09-03", "read_on": "2026-11-29",
                                    "evaluations": {"terminal_bench_4": pro, "lcr": pro}, "pricing": {"in": 10, "out": 50}}}}

    def answers(self, selector_name, seconds):
        # The measured median answer time (chatgpt_pro.median_latency, tested on its own below).
        self.latency[selector_name] = seconds

    def select(self, role, runtime=None, **kwargs):
        return selector.select_option(self.roster, runtime or {}, self.state, role, fleet=fleetctl,
                                      no_explore=True, persist_receipts=False, **kwargs)

    # BR-SELECT-013
    def test_chat_takes_a_review_its_model_fits_even_when_a_paid_route_is_a_little_cheaper(self):
        rows = json.loads((self.state / "evidence/levels.json").read_text())["rows"]
        for row in rows:
            row["own_cost"] = {pool: {"percent_per_task": .0005} for pool in row["own_cost"]}
        (self.state / "evidence/levels.json").write_text(json.dumps({"rows": rows}))
        self.grades(high=.75, pro=.76)
        result = self.select("review")
        paid = next(item for item in result["top3"] if item["pool"] == "claude")
        self.assertLess(paid["expected_cost"], result["choice"]["expected_cost"])   # Claude is a little cheaper
        self.assertEqual(result["choice"]["pool"], "chatgpt-work")
        self.assertEqual(result["chat_preference"]["route"], "crossfeed-chat")
        self.assertGreaterEqual(result["chat_preference"]["chat_p_success"],
                                result["chat_preference"]["best_p_success"] - selector.CHAT_FIT_MARGIN)

    def test_control_a_chat_model_that_does_not_fit_gets_no_preference(self):
        self.grades(high=.2, pro=.2)
        result = self.select("review")
        self.assertIsNone(result["chat_preference"])
        best = max(item["p_success"] for item in result["top3"])
        self.assertLess(next(i for i in result["top3"] if i["pool"] == "chatgpt-work")["p_success"],
                        best - selector.CHAT_FIT_MARGIN)

    def test_chat_never_takes_a_job_that_edits_files(self):
        # MUST NOT: implementation writes in a worktree; the relay is read-only text.
        result = self.select("implementation")
        self.assertNotEqual(result["choice"]["pool"], "chatgpt-work")
        self.assertTrue(any(reason.startswith("chatgpt:latest-") and reason.endswith("mode write")
                            for reason in result["rejected"]), result["rejected"])
        # control: the same lanes are seen and chosen for a read-only job
        self.assertEqual(self.select("implementation", mode="read-only")["choice"]["pool"], "chatgpt-work")

    def test_a_worker_the_relay_pauses_is_not_preferred(self):
        for lane in self.roster["lanes"]:
            if lane.get("harness") == "chatgpt-chat":
                lane["gateway_status"] = {"rate_limited": True}
        result = self.select("review")
        self.assertNotEqual(result["choice"]["pool"], "chatgpt-work")
        self.assertIn("chatgpt:latest-high: worker quota paused", result["rejected"])

    def test_a_chat_route_slower_than_the_job_allows_is_not_preferred(self):
        self.answers("chatgpt:latest-high", 2000)
        self.answers("chatgpt:latest-pro", 2000)
        result = self.select("review")                       # ordinary: 900 s
        self.assertIsNone(result["chat_preference"])
        self.assertEqual({i["chat_latency"]["median_s"] for i in result["top3"] if i["pool"] == "chatgpt-work"}, {2000})
        # control: answers within the budget keep the preference
        self.latency.clear()
        self.answers("chatgpt:latest-pro", 400)
        self.assertEqual(self.select("review")["chat_preference"]["latency"]["median_s"], 400)

    # BR-SELECT-014
    def test_gpt_6_pro_takes_hard_reasoning_ahead_of_opus(self):
        self.answers("chatgpt:latest-pro", 420)
        result = self.select("hard-reasoning")
        self.assertEqual(result["choice"]["model_key"], "chatgpt:latest-pro")
        self.assertEqual(result["hard_reasoning_preference"]["route"], "gpt-pro")
        self.assertEqual(result["hard_reasoning_preference"]["latency"]["median_s"], 420)

    def test_a_hard_review_goes_to_gpt_6_pro_and_an_ordinary_one_follows_the_scores(self):
        self.assertEqual(self.select("review", difficulty="hard")["hard_reasoning_preference"]["route"], "gpt-pro")
        self.assertIsNone(self.select("review")["hard_reasoning_preference"])

    def test_opus_is_the_fallback_when_pro_is_paused_slow_or_turned_off(self):
        paused = {"chatgpt_pro_blocks": {"chatgpt-work": {"until": fleetctl.iso(SELECT_NOW + dt.timedelta(hours=3))}}}
        self.assertEqual(self.select("hard-reasoning", paused)["hard_reasoning_preference"]["route"], "opus")
        self.answers("chatgpt:latest-pro", 2400)              # hard: 1800 s
        self.assertEqual(self.select("hard-reasoning")["hard_reasoning_preference"]["route"], "opus")
        self.latency.clear()
        self.roster["policy"]["selector"]["prefer_gpt_pro_hard_reasoning"] = False
        self.assertEqual(self.select("hard-reasoning")["hard_reasoning_preference"]["route"], "opus")

    def test_an_ungraded_pro_is_not_sent_hard_reasoning(self):
        del self.roster["benchmark_priors"]["gpt-6-astra"]
        self.assertEqual(self.select("hard-reasoning")["hard_reasoning_preference"]["route"], "opus")


class AnswerTimeTests(unittest.TestCase):
    def test_the_median_comes_from_answered_chat_runs_of_the_last_14_days(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            def row(seconds, days_ago=0, rc=0, harness="chatgpt-chat", name="chatgpt:latest-pro"):
                end = SELECT_NOW - dt.timedelta(days=days_ago, hours=1)
                return json.dumps({"harness": harness, "selector": name, "returncode": rc,
                                   "started_at": fleetctl.iso(end - dt.timedelta(seconds=seconds)), "ended_at": fleetctl.iso(end)})
            lines = [row(300), row(400), row(500), row(9000, days_ago=20), row(5, rc=1), row(1, harness="claude"),
                     row(60, name="chatgpt:latest-high")]
            (state / "runs.jsonl").write_text("\n".join(lines) + "\n")
            median = fleetctl.chatgpt_pro.median_latency
            self.assertEqual(median(state, "chatgpt:latest-pro", now=SELECT_NOW), 400)
            self.assertIsNone(median(state, "chatgpt:latest-high", now=SELECT_NOW))   # one answer is not a median
            self.assertIsNone(median(Path(folder) / "missing", "chatgpt:latest-pro", now=SELECT_NOW))
