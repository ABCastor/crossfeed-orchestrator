"""BR-SELECT-016: put a fitting plan first without forcing its smartest model."""
import datetime as dt
import json
import unittest

from tests import test_business_max_first
from tests.test_business_round14 import ChatFirstRoutingTests, fleetctl, quality_row, selector
from tests.test_levels import snapshot, tiered_roster


class PriorityRoutingTests(unittest.TestCase):
    setUp = ChatFirstRoutingTests.setUp
    grades = ChatFirstRoutingTests.grades
    pick = test_business_max_first.MaxFirstRoutingTests.pick
    evidence = test_business_max_first.MaxFirstRoutingTests.evidence

    # BR-SELECT-016
    def test_priority_takes_a_fitting_job_where_high_takes_the_cheaper_plan(self):
        self.evidence(codex_rate=.76)
        high = self.pick("implementation", "high")
        self.assertEqual(high["choice"]["pool"], "claude")
        self.assertIsNone(high["priority_preference"])
        result = self.pick("implementation", "priority")
        self.assertEqual(result["choice"]["pool"], "codex")
        preference = result["priority_preference"]
        self.assertEqual((preference["pool"], preference["margin"]), ("codex", .10))
        self.assertGreaterEqual(preference["priority_p_success"], preference["best_p_success"] - .10)
        self.assertIsNone(result["max_preference"])

    # BR-SELECT-016
    def test_priority_does_not_take_a_job_outside_the_margin(self):
        self.evidence(codex_rate=.2)
        result = self.pick("implementation", "priority")
        self.assertEqual(result["choice"]["pool"], "claude")
        self.assertIsNone(result["priority_preference"])

    # BR-SELECT-016, BR-SELECT-012
    def test_priority_uses_the_cheaper_model_on_an_easy_job_but_max_still_uses_astra(self):
        self.evidence(codex_rate=.76)
        path = self.state / "evidence/levels.json"
        rows = json.loads(path.read_text())["rows"]
        rows.append(dict(quality_row("gpt-6-astra", "high", pass_rate=.8),
                         own_cost={"codex": {"percent_per_task": 20.0}}))
        path.write_text(json.dumps({"rows": rows}))
        priority = self.pick("implementation", "priority", difficulty="easy")
        forced = self.pick("implementation", "on", difficulty="easy")
        self.assertEqual((priority["choice"]["pool"], priority["choice"]["model_key"]), ("codex", "gpt-6.1-sol"))
        self.assertEqual((forced["choice"]["pool"], forced["choice"]["model_key"]), ("codex", "gpt-6-astra"))
        self.assertLess(priority["choice"]["estimated_price"], forced["choice"]["estimated_price"])
        self.assertEqual(forced["max_preference"]["route"], "max-plan")
        self.assertIsNone(forced["priority_preference"])

    # BR-SELECT-016
    def test_priority_preserves_exact_irreversible_and_chat_exceptions(self):
        self.evidence(codex_rate=.8)
        exact = self.pick("implementation", "priority", target=("claude", "claude-opus-5-5"))
        self.assertEqual(exact["choice"]["pool"], "claude")
        self.assertIsNone(exact["priority_preference"])
        irreversible = self.pick("implementation", "priority", stakes="irreversible")
        self.assertIsNone(irreversible["priority_preference"])
        chat = self.pick("review", "priority")
        self.assertEqual(chat["choice"]["pool"], "chatgpt-work")
        self.assertIsNone(chat["priority_preference"])

    # BR-SELECT-016
    def test_priority_uses_high_quota_bands_and_stops_at_provider_refusals(self):
        roster = tiered_roster()
        pool = "opencode-go"
        lane = dict(fleetctl.lane_map(roster)["k3"], max_parallel=3)
        for used, expected_lane, state, cap in ((80, "k3", "CONSERVE", 3), (99, "flash", "CRITICAL", 1)):
            with self.subTest(used=used):
                for level in ("priority", "high"):
                    runtime = {"switches": {pool: level}, "quota_snapshots": {pool: snapshot(used)}}
                    if used >= 98 and level == "high":
                        # BR-RESERVE-001 (owner, 8 Dec 2026): below Priority the last 2% is kept.
                        with self.assertRaisesRegex(fleetctl.FleetError, "BR-RESERVE-001"):
                            fleetctl.choose_lane(roster, runtime, "default", "read-only", "text")
                        continue
                    choice = fleetctl.choose_lane(roster, runtime, "default", "read-only", "text")
                    self.assertEqual(choice["lane_id"], expected_lane)
                    self.assertEqual(fleetctl.effective_cap(lane, state, None, level), cap)
        until = fleetctl.iso(fleetctl.utc_now() + dt.timedelta(hours=1))
        runtime = {"switches": {pool: "priority"}, "quota_snapshots": {pool: snapshot(5)},
                   "pool_circuits": {pool: {"until": until}}}
        with self.assertRaisesRegex(fleetctl.FleetError, "opencode-go exhausted"):
            fleetctl.choose_lane(roster, runtime, "default", "read-only", "text")


if __name__ == "__main__":
    unittest.main()
