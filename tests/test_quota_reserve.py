"""BR-RESERVE-001: below Priority a plan keeps its last 2%, and its dearest model waits at 90%.

The failure this guards against (8 Dec 2026): helpers named by model ran Kimi on an OpenCode Go plan that was
used up and GPT-6.2 Astra on Codex at 90% on High, for shopping research. The gate must refuse those at
Normal and High, name something cheaper, and let Priority and Max spend the reserve.
"""

import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import fleetctl
from tests.test_switch_respected import fixture_roster


def snapshot(**used):
    now = fleetctl.utc_now()
    windows = {name: {"used_percent": value, "window_minutes": minutes,
                      "reset_at": fleetctl.iso(now + dt.timedelta(days=3))}
               for name, (value, minutes) in used.items()}
    return {"observed_at": fleetctl.iso(now), "source": "test", "windows": windows}


class QuotaReserveTests(unittest.TestCase):
    def setUp(self):
        self.roster = fixture_roster()
        self.state = Path(tempfile.mkdtemp())
        self.go_model = next(lane["model_key"] for lane in self.roster["lanes"]
                             if lane.get("quota_pool") == "opencode-go" and fleetctl._lane_is_admitted(lane))

    def runtime(self, pool, level, **used):
        return {"switches": {pool: level} if level else {}, "quota_snapshots": {pool: snapshot(**used)}}

    def test_normal_and_high_keep_the_last_two_percent_priority_and_max_spend_it(self):
        for level in ("normal", "high", "low"):
            verdict = fleetctl.quota_reserve(self.roster, self.runtime("opencode-go", level, weekly=(98.5, 10080)),
                                             "opencode-go", self.go_model)
            self.assertIsNotNone(verdict, level)
            self.assertEqual(verdict["why"], "reserve")
            self.assertIn("last 2%", verdict["message"])
        for level in ("priority", "forced"):
            self.assertIsNone(fleetctl.quota_reserve(
                self.roster, self.runtime("opencode-go", level, weekly=(98.5, 10080)), "opencode-go", self.go_model))
        self.assertIsNone(fleetctl.quota_reserve(
            self.roster, self.runtime("opencode-go", "normal", weekly=(50, 10080)), "opencode-go", self.go_model))

    def test_a_used_up_plan_refuses_by_name(self):
        verdict = fleetctl.quota_reserve(self.roster, self.runtime("opencode-go", "normal", monthly=(100, 43200)),
                                         "opencode-go", self.go_model)
        self.assertEqual(verdict["why"], "used up")

    def test_an_expensive_model_is_refused_before_the_reserve_while_a_cheap_one_still_fits(self):
        draws = {self.go_model: 1000}   # requests per window: 40 helper requests are 4%
        with patch.object(fleetctl.go_quota_tariffs, "typical_requests",
                          side_effect=lambda plan, model, column: draws.get(model, 1_000_000)):
            verdict = fleetctl.quota_reserve(self.roster, self.runtime("opencode-go", "normal", weekly=(95, 10080)),
                                             "opencode-go", self.go_model)
            self.assertEqual(verdict["why"], "reserve")
            self.assertTrue(verdict["instead"], "a cheaper Go model that still fits is named")
            self.assertNotIn(self.go_model, verdict["instead"][0])

    def test_codex_at_ninety_on_high_holds_its_dearest_model_and_names_a_cheaper_one(self):
        models = [key for key in fleetctl.current_models(self.roster, "codex")
                  if not fleetctl.model_blocked(self.roster, {}, "codex", key)]
        self.assertGreaterEqual(len(models), 2)
        dear, cheap = models[0], models[-1]
        prices = {key: {"cost": {"output": 10.0}} for key in models}
        prices[dear] = {"cost": {"output": 40.0}}
        (self.state / "codex-cli-list-prices.json").write_text(json.dumps(prices))
        runtime = self.runtime("codex", "high", weekly=(90, 10080))
        verdict = fleetctl.quota_reserve(self.roster, runtime, "codex", dear, state_dir=self.state)
        self.assertEqual(verdict["why"], "dearest model")
        self.assertIn("High", verdict["message"])
        self.assertIsNone(fleetctl.quota_reserve(self.roster, runtime, "codex", cheap, state_dir=self.state))
        self.assertIsNone(fleetctl.quota_reserve(self.roster, self.runtime("codex", "priority", weekly=(90, 10080)),
                                                 "codex", dear, state_dir=self.state))

    def test_a_held_reset_does_not_hide_ninety_percent(self):
        runtime = self.runtime("codex", "high", weekly=(90, 10080))
        runtime["quota_snapshots"]["codex"]["resets"] = [{"left": 1, "clears": ["weekly"]}]
        models = [key for key in fleetctl.current_models(self.roster, "codex")
                  if not fleetctl.model_blocked(self.roster, {}, "codex", key)]
        prices = {key: {"cost": {"output": 10.0}} for key in models}
        prices[models[0]] = {"cost": {"output": 40.0}}
        (self.state / "codex-cli-list-prices.json").write_text(json.dumps(prices))
        verdict = fleetctl.quota_reserve(self.roster, runtime, "codex", models[0], state_dir=self.state)
        self.assertIsNotNone(verdict)

    def test_routing_skips_a_lane_on_the_reserve(self):
        runtime = self.runtime("opencode-go", "normal", weekly=(99, 10080))
        roster = copy.deepcopy(self.roster)
        role = next(name for name, policy in roster["routing"]["roles"].items()
                    if any(lane.startswith("opencode-go-") for band in policy.values()
                           if isinstance(band, list) for lane in band))
        try:
            lane = fleetctl.choose_lane(roster, runtime, role, "read-only", "text")
            self.assertNotEqual(lane.get("quota_pool"), "opencode-go")
        except fleetctl.FleetError as error:
            self.assertIn("BR-RESERVE-001", str(error))


class NamedOnlyTests(unittest.TestCase):
    """BR-RESERVE-002: a listed model is never routed to on its own; naming it still works."""

    def test_listed_models_are_skipped_by_routing_and_selection(self):
        roster = fixture_roster()
        runtime = {"switches": {}, "quota_snapshots": {}}
        lane = next(l for l in roster["lanes"] if l.get("quota_pool") == "opencode-go" and fleetctl._lane_is_admitted(l))
        self.assertIsNone(fleetctl.named_only_model(roster, lane["model_key"]))
        roster.setdefault("policy", {}).setdefault("selector", {})["named_only_models"] = [lane["model_key"]]
        self.assertEqual(fleetctl.named_only_model(roster, "opencode-go/" + lane["model_key"]), lane["model_key"])
        from scripts import selector
        options, rejected = selector.enumerate_options(roster, runtime, "research", fleet=fleetctl)
        self.assertFalse([o for o in options if o.get("model") == lane["model_key"]])
        self.assertTrue(any("BR-RESERVE-002" in r for r in rejected))
        options, _ = selector.enumerate_options(roster, runtime, "research", fleet=fleetctl,
                                                explicit_pools={"opencode-go"})
        self.assertIsNotNone(options)


if __name__ == "__main__":
    unittest.main()
