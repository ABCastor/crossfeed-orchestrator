"""BR-SELECT-015: a plan set to Max goes first for any job it does nearly as well as the best route.

Runs on the selector itself; no model, relay or reset is ever reached."""
from __future__ import annotations

import json
import unittest

import tests.test_business_round14 as r14
from tests.test_business_round14 import fleetctl, quality_row, selector


class MaxFirstRoutingTests(unittest.TestCase):
    setUp = r14.ChatFirstRoutingTests.setUp
    grades = r14.ChatFirstRoutingTests.grades
    answers = r14.ChatFirstRoutingTests.answers

    def evidence(self, codex_rate, claude_rate=.8):
        # Max runs Codex's smartest model, here GPT-6 Astra graded through the shared benchmark priors.
        self.grades(high=codex_rate, pro=codex_rate)
        # Codex costs twenty times Claude's debit per task, so Normal prefers Claude on price.
        rows = [dict(quality_row("gpt-6.1-sol", "high", pass_rate=codex_rate, price=.01),
                     own_cost={"codex": {"percent_per_task": 2.0}}),
                dict(quality_row("claude-opus-5-5", "high", pass_rate=claude_rate, price=.01),
                     own_cost={"claude": {"percent_per_task": .1}})]
        (self.state / "evidence/levels.json").write_text(json.dumps({"rows": rows}))

    def pick(self, role, codex_level, **kwargs):
        return selector.select_option(self.roster, {"switches": {"codex": codex_level}}, self.state, role,
                                      fleet=fleetctl, no_explore=True, persist_receipts=False, **kwargs)

    def test_max_takes_a_job_it_does_nearly_as_well_where_normal_takes_the_cheaper_plan(self):
        self.evidence(codex_rate=.76)
        normal = self.pick("implementation", "normal")
        self.assertEqual(normal["choice"]["pool"], "claude")
        self.assertIsNone(normal["max_preference"])
        forced = self.pick("implementation", "forced")
        self.assertEqual(forced["choice"]["pool"], "codex")
        self.assertEqual(forced["max_preference"]["pool"], "codex")
        self.assertGreaterEqual(forced["max_preference"]["max_p_success"],
                                forced["max_preference"]["best_p_success"] - selector.MAX_FIT_MARGIN)

    def test_control_max_does_not_take_a_job_it_does_clearly_worse(self):
        self.evidence(codex_rate=.2)
        forced = self.pick("implementation", "forced")
        self.assertIsNone(forced["max_preference"])
        self.assertEqual(forced["choice"]["pool"], "claude")

    def test_crossfeed_chat_still_goes_first_for_the_text_jobs_it_fits(self):
        self.evidence(codex_rate=.8)
        result = self.pick("review", "forced")
        self.assertEqual(result["choice"]["pool"], "chatgpt-work")
        self.assertIsNone(result["max_preference"])

    def test_an_exact_request_is_never_overridden(self):
        self.evidence(codex_rate=.8)
        result = self.pick("implementation", "forced", allow="claude:claude-opus-5-5:*")
        self.assertEqual(result["choice"]["pool"], "claude")


if __name__ == "__main__":
    unittest.main()
