"""BR-QUOTA-006 (hours from the setting) and BR-QUOTA-007 (what happens when a limit runs out), plus the More tabs.

No test spends a real reset: every claim is a fake callable.
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fleetctl
import panel_prefs
from tests.test_business_round12c import NOW, grant, runtime

TICKET = "\U0001F39F\uFE0F"
COIN = "\U0001FA99"


def policy(mode, hours=12):
    return {"limit_policy": {"mode": mode, "min_hours": hours}}


class LimitPolicyPrefsTests(unittest.TestCase):
    # BR-QUOTA-007
    def test_the_default_is_notify_and_twelve_hours(self):
        self.assertEqual(panel_prefs.normalize({})["limit_policy"], {"mode": "notify", "min_hours": 12})

    def test_the_three_modes_are_kept_and_anything_else_is_notify(self):
        for mode in ("notify", "quiet", "auto"):
            self.assertEqual(panel_prefs.normalize(policy(mode))["limit_policy"]["mode"], mode)
        for bad in ("when_used_up", "", None, 3, ["auto"]):
            self.assertEqual(panel_prefs.normalize({"limit_policy": {"mode": bad}})["limit_policy"]["mode"], "notify")
        self.assertEqual(panel_prefs.normalize({"limit_policy": "auto"})["limit_policy"]["mode"], "notify")

    def test_min_hours_is_a_whole_number_from_1_to_168(self):
        for good in (1, 12, 48, 168):
            self.assertEqual(panel_prefs.normalize(policy("auto", good))["limit_policy"]["min_hours"], good)
        for bad in (0, -1, 169, 1.5, "12", True, None):
            self.assertEqual(panel_prefs.normalize(policy("auto", bad))["limit_policy"]["min_hours"], 12, bad)

    def test_the_older_auto_use_setting_migrates_to_auto_and_is_dropped_on_write(self):
        migrated = panel_prefs.normalize({"auto_use_resets": "when_used_up"})
        self.assertEqual(migrated["limit_policy"], {"mode": "auto", "min_hours": 12})
        self.assertNotIn("auto_use_resets", migrated)
        self.assertEqual(panel_prefs.normalize({"auto_use_resets": "off"})["limit_policy"]["mode"], "notify")
        # An explicit new choice outranks a stale old key another writer left behind.
        both = panel_prefs.normalize({"auto_use_resets": "when_used_up", **policy("quiet", 6)})
        self.assertEqual(both["limit_policy"], {"mode": "quiet", "min_hours": 6})
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            target = Path(folder) / "panel.json"
            written = panel_prefs.save({"auto_use_resets": "when_used_up"}, target)
            self.assertNotIn("auto_use_resets", written)
            self.assertNotIn("auto_use_resets", json.loads(target.read_text()))
            self.assertEqual(json.loads(target.read_text())["limit_policy"]["mode"], "auto")

    def test_a_partial_change_merges_and_an_older_writers_word_still_works(self):
        base = panel_prefs.normalize(policy("auto", 24))
        self.assertEqual(panel_prefs.apply_change(base, {"limit_policy": {"min_hours": 6}})["limit_policy"],
                         {"mode": "auto", "min_hours": 6})
        self.assertEqual(panel_prefs.apply_change(base, {"limit_policy": {"mode": "quiet"}})["limit_policy"],
                         {"mode": "quiet", "min_hours": 24})
        self.assertEqual(panel_prefs.apply_change(base, {"auto_use_resets": "off"})["limit_policy"]["mode"], "notify")


class MoreTabsTests(unittest.TestCase):
    # BR-QUOTA-007 is about limits; this is the contract's decision 2.
    def test_the_default_more_tabs_are_the_four_the_operator_named(self):
        doc = panel_prefs.normalize({})
        self.assertEqual(doc["more_tabs"], ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work"])
        self.assertEqual(doc["tabs"][0], "overview")
        self.assertEqual(doc["tabs"][-1], "other")

    def test_more_tabs_keep_their_order_drop_unknowns_and_never_hold_overview_or_other(self):
        doc = panel_prefs.normalize({"more_tabs": ["opencode", "overview", "other", "nope-tab", "claude", "opencode", "Bad Id"]})
        self.assertEqual(doc["more_tabs"], ["opencode", "claude"])

    def test_a_tab_is_shown_in_more_or_off_never_two(self):
        doc = panel_prefs.normalize({"hidden_tabs": ["copilot"], "more_tabs": ["copilot", "codex"]})
        self.assertEqual(doc["hidden_tabs"], ["copilot"])
        self.assertEqual(doc["more_tabs"], ["codex"])

    def test_an_empty_list_is_the_operators_choice_and_is_kept(self):
        self.assertEqual(panel_prefs.normalize({"more_tabs": []})["more_tabs"], [])
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            target = Path(folder) / "panel.json"
            panel_prefs.save({"more_tabs": []}, target)
            self.assertEqual(panel_prefs.load(target)["more_tabs"], [])

    def test_open_on_and_last_tab_may_name_a_more_tab(self):
        doc = panel_prefs.normalize({"open_on": "copilot", "last_tab": "openrouter-free"})
        self.assertEqual((doc["open_on"], doc["last_tab"]), ("copilot", "openrouter-free"))

    def test_a_partial_change_replaces_the_more_list(self):
        base = panel_prefs.normalize({})
        self.assertEqual(panel_prefs.apply_change(base, {"more_tabs": ["codex"]})["more_tabs"], ["codex"])


class AutoHoursTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.calls = []
        env = mock.patch.dict(os.environ, {"FLEET_NO_AUTO_USE_RESETS": ""})
        env.start()
        self.addCleanup(env.stop)

    def claim(self, key, state_dir, overlay):
        self.calls.append(key)
        return {"ok": True, "sent": True, "key": key}

    def reading(self, reset_hours):
        windows = {"weekly": {"used_percent": 100, "window_minutes": 10080, "label": "Weekly",
                              "reset_at": fleetctl.iso(NOW + dt.timedelta(hours=reset_hours))}}
        return {"claude": {"available": True, "windows": windows, "resets": [grant(("weekly",))]}}

    # BR-QUOTA-006
    def test_the_hours_come_from_the_setting(self):
        self.assertEqual(fleetctl.auto_use_resets(self.state, self.reading(20), now=NOW, prefs=policy("auto", 24), claim=self.claim), [])
        self.assertEqual(fleetctl.auto_use_resets(self.state, self.reading(24), now=NOW, prefs=policy("auto", 24), claim=self.claim), [])
        self.assertEqual(self.calls, [])
        spent = fleetctl.auto_use_resets(self.state, self.reading(25), now=NOW, prefs=policy("auto", 24), claim=self.claim)
        self.assertEqual([row["window"] for row in spent], ["weekly"])
        self.assertEqual(self.calls, ["weekly"])

    def test_a_short_setting_spends_on_a_nearer_reset(self):
        spent = fleetctl.auto_use_resets(self.state, self.reading(3), now=NOW, prefs=policy("auto", 2), claim=self.claim)
        self.assertEqual(len(spent), 1)

    def test_only_auto_spends(self):
        for mode in ("notify", "quiet"):
            self.assertEqual(fleetctl.auto_use_resets(self.state, self.reading(60), now=NOW, prefs=policy(mode), claim=self.claim), [])
        self.assertEqual(self.calls, [])

    def test_the_older_setting_still_spends_as_auto_with_twelve_hours(self):
        legacy = {"auto_use_resets": "when_used_up"}
        self.assertEqual(fleetctl.auto_use_resets(self.state, self.reading(12), now=NOW, prefs=legacy, claim=self.claim), [])
        self.assertEqual(len(fleetctl.auto_use_resets(self.state, self.reading(13), now=NOW, prefs=legacy, claim=self.claim)), 1)


def pool(pool_id="claude", name="Claude", used=100, reset_at=None, held=0, resets=None, credits=None, scope=None, window="weekly", title="Weekly"):
    limit = {"name": window, "title": title, "kind": "window", "used_percent": used, "reset_at": reset_at,
             "resets_held": held, "active": True}
    if scope:
        limit["scope"] = scope
    row = {"pool": pool_id, "name": name, "limits": [limit]}
    if resets is not None:
        row["limit_resets"] = resets
    if credits is not None:
        row["credits"] = credits
    return row


RESET_AT = fleetctl.iso(NOW + dt.timedelta(hours=60))


class UsedUpNoticeTests(unittest.TestCase):
    def notices(self, pools, mode="notify", state=None, at=NOW):
        return fleetctl.used_up_notices(pools, state, at, policy(mode))

    # BR-QUOTA-007
    def test_a_used_up_window_names_the_held_reset_and_the_credits_in_fewest_words(self):
        rows = [pool(held=1, resets=[grant(("weekly",), key="weekly-k")], reset_at=RESET_AT),
                pool("codex", "Codex", reset_at=RESET_AT, credits={"balance": 11872, "unit": "credits"}, window="weekly", title="Weekly")]
        found = self.notices(rows)
        self.assertEqual([n["title"] for n in found], ["Claude weekly used up", "Codex weekly used up"])
        claude, codex = found
        self.assertEqual(claude["text"], f"Claude weekly used up · {TICKET} 1 reset")
        self.assertEqual(claude["resets"], {"count": 1, "key": "weekly-k"})
        self.assertIsNone(claude["credits"])
        self.assertEqual(codex["text"], f"Codex weekly used up · {COIN} 11,872 credits")
        self.assertEqual(codex["credits"], {"balance": 11872, "unit": "credits"})
        self.assertIsNone(codex["resets"])
        self.assertEqual((claude["kind"], claude["tab"], codex["tab"]), ("used_up", "claude", "codex"))
        self.assertEqual(claude["id"], f"claude/weekly/{RESET_AT}")

    def test_both_helps_are_named_and_nothing_helping_is_just_the_title(self):
        both = pool("codex", "Codex", held=2, resets=[grant(("weekly",), left=2)], credits={"balance": 5, "unit": "credits"}, reset_at=RESET_AT)
        self.assertEqual(self.notices([both])[0]["text"], f"Codex weekly used up · {TICKET} 2 resets · {COIN} 5 credits")
        self.assertEqual(self.notices([pool(reset_at=RESET_AT)])[0]["text"], "Claude weekly used up")

    def test_codex_reset_credits_are_the_held_resets_and_are_named_once(self):
        row = pool("codex", "Codex", held=2, resets=[grant(("weekly", "session"), left=2, key="codex-weekly")],
                   credits={"balance": 2, "unit": "limit resets"}, reset_at=RESET_AT)
        found = self.notices([row])[0]
        self.assertEqual(found["text"], f"Codex weekly used up · {TICKET} 2 resets")
        self.assertIsNone(found["credits"])
        self.assertEqual(found["resets"], {"count": 2, "key": "codex-weekly"})

    def test_a_window_below_99_5_percent_is_not_used_up(self):
        self.assertEqual(self.notices([pool(used=99, reset_at=RESET_AT)]), [])
        self.assertEqual(len(self.notices([pool(used=99.5, reset_at=RESET_AT)])), 1)

    def test_a_scoped_window_says_its_scope(self):
        found = self.notices([pool(scope="Fable only", window="claude-weekly-scoped-fable", title="Weekly", reset_at=RESET_AT)])
        self.assertEqual(found[0]["title"], "Claude fable weekly used up")

    def test_quiet_has_no_entries_notify_and_auto_do(self):
        rows = [pool(reset_at=RESET_AT)]
        self.assertEqual(self.notices(rows, "quiet"), [])
        self.assertEqual(len(self.notices(rows, "notify")), 1)
        self.assertEqual(len(self.notices(rows, "auto")), 1)   # no reset applies, so it behaves as notify

    def test_auto_waits_while_a_reset_it_just_spent_is_read_back(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            state = Path(folder)
            (state / "auto-resets.json").write_text(json.dumps({"windows": {"weekly": fleetctl.iso(NOW - dt.timedelta(minutes=5))}}))
            rows = [pool(reset_at=RESET_AT, held=1, resets=[grant(("weekly",))])]
            self.assertEqual(self.notices(rows, "auto", state), [])
            self.assertEqual(len(self.notices(rows, "notify", state)), 1)
            self.assertEqual(len(self.notices(rows, "auto", state, NOW + dt.timedelta(hours=13))), 1)

    def test_an_expired_or_unrelated_reset_is_not_offered(self):
        expired = pool(reset_at=RESET_AT, held=1, resets=[grant(("weekly",), expires_days=-1)])
        other = pool(reset_at=RESET_AT, held=0, resets=[grant(("claude-weekly-scoped-fable",), key="fable")])
        for row in (expired, other):
            self.assertIsNone(self.notices([row])[0]["resets"])

    def test_nothing_secret_rides_in_an_entry(self):
        row = pool(reset_at=RESET_AT, held=1, resets=[{**grant(("weekly",), key="weekly-k"), "grant_id": "SECRET-GRANT"}])
        self.assertNotIn("SECRET-GRANT", json.dumps(self.notices([row])))


class GlanceNoticeTests(unittest.TestCase):
    def setUp(self):
        self.roster = json.loads((ROOT / "examples" / "access-overlay.example.json").read_text())
        self.roster.pop("provider_sources", None)
        self.roster.pop("chatgpt_gateway", None)
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def glance(self, state, mode):
        with mock.patch.object(fleetctl, "utc_now", return_value=NOW):
            overview = fleetctl.fleet_overview(self.roster, state, self.dir, NOW)
            return fleetctl.glance_payload(self.dir / "o.json", self.roster, overview, "claude", self.dir, prefs=policy(mode))

    def test_the_glance_lists_the_used_up_window_with_the_held_reset(self):
        glance = self.glance(runtime(100, [grant(("weekly",), key="weekly-k")]), "notify")
        used_up = [n for n in glance["notices"] if n["kind"] == "used_up"]
        self.assertEqual(len(used_up), 1, glance["notices"])
        self.assertEqual(used_up[0]["title"], "Claude weekly used up")
        self.assertEqual(used_up[0]["resets"], {"count": 1, "key": "weekly-k"})
        self.assertTrue(used_up[0]["text"].endswith(f"{TICKET} 1 reset"), used_up[0]["text"])

    def test_quiet_mode_leaves_the_glance_without_entries_and_the_pool_still_reads_used_up(self):
        glance = self.glance(runtime(100, [grant(("weekly",))]), "quiet")
        self.assertEqual([n for n in glance["notices"] if n["kind"] == "used_up"], [])
        self.assertTrue(glance["title"].startswith("Claude used up"), glance["title"])

    def test_the_automatic_use_notice_is_still_there_beside_the_entries(self):
        (self.dir / "auto-resets.json").write_text(json.dumps({"notice": {
            "text": "Used the weekly reset automatically", "at": fleetctl.iso(NOW - dt.timedelta(hours=1)), "window": "weekly"}}))
        glance = self.glance(runtime(10, []), "auto")
        self.assertEqual([n["kind"] for n in glance["notices"]], ["auto_reset"])


if __name__ == "__main__":
    unittest.main()
