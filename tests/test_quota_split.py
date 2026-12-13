"""Tests for shared-account quota split, Pi local merging, stale idle_windows retention, and multi-account AGY helpers."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import fleetctl
import quota_split
import subscriptions


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


NOW = 1796600000.0  # fixed epoch inside a 7-day window
H = int(NOW // 3600)
RESET = dt.datetime.fromtimestamp(NOW + 4 * 86400, tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")


class QuotaSplitTests(unittest.TestCase):
    def test_idle_mac_quota_jump_attributes_100pct_to_other_and_estimates_tokens(self):
        # Prior hours (H-4, H-3): Mac active with 2% jumps each -> calibrates ~2M tokens/pct.
        # Hour H-1: Mac completely idle (0 tokens), quota jumps +10%.
        pts = [
            [(H - 4) * 3600 + 60, 0],
            [(H - 4) * 3600 + 1800, 2],
            [(H - 3) * 3600 + 60, 2],
            [(H - 3) * 3600 + 1800, 4],
            [(H - 1) * 3600 + 60, 4],
            [(H - 1) * 3600 + 1800, 14],
        ]
        usage_cost = {
            "hourly": [
                [H - 4, 4_000_000, 2.0, True],
                [H - 3, 4_000_000, 2.0, True],
            ]
        }
        attr = quota_split.attribute(
            used_percent=14,
            window_minutes=10080,
            reset_at=RESET,
            history_points=pts,
            usage_cost=usage_cost,
            now=NOW,
            shared=True,
            label="Other / family",
        )
        self.assertIsNotNone(attr)
        self.assertEqual(attr["local_percent"], 4.0)
        self.assertEqual(attr["other_percent"], 10.0)
        self.assertEqual(attr["local_tokens"], 8_000_000)
        self.assertEqual(attr["other_tokens_est"], 20_000_000)
        self.assertEqual(attr["basis"], "quota_deltas")
        line = quota_split.summary_line(attr)
        self.assertIn("This Mac 4% (8M)", line)
        self.assertIn("Other / family 10% (~20M est.)", line)

    def test_pi_local_usage_prevents_blaming_other_on_codex(self):
        # Codex CLI only saw 0 tokens in hour H-2, while Pi ran 40M tokens locally.
        pts = [
            [(H - 2) * 3600 + 60, 0],
            [(H - 2) * 3600 + 1800, 10],
            [(H - 1) * 3600 + 60, 10],
            [(H - 1) * 3600 + 1800, 15],
        ]
        native_cost = {"hourly": [[H - 1, 10_000_000, 5.0, True]]}
        pi_hourly = {H - 2: (40_000_000, 18.0, True)}
        merged = quota_split.merge_local_hourly("codex", native_cost, pi_hourly)
        attr = quota_split.attribute(
            used_percent=15,
            window_minutes=10080,
            reset_at=RESET,
            history_points=pts,
            usage_cost=merged,
            now=NOW,
            shared=True,
            label="Peer / other",
        )
        self.assertEqual(attr["local_percent"], 15.0)
        self.assertEqual(attr["other_percent"], 0.0)
        self.assertEqual(attr["local_tokens"], 50_000_000)

    def test_claude_pi_merge_takes_max_to_avoid_double_counting(self):
        native_cost = {"hourly": [[H - 1, 12_000_000, 6.0, True]]}
        pi_hourly = {H - 1: (10_000_000, 5.0, True), H - 2: (8_000_000, 4.0, True)}
        merged = quota_split.merge_local_hourly("claude", native_cost, pi_hourly, overlap_claude=True)
        by_h = {row[0]: row for row in merged["hourly"]}
        self.assertEqual(by_h[H - 1][1], 12_000_000)  # max, not sum
        self.assertEqual(by_h[H - 2][1], 8_000_000)

    def test_multi_tick_same_hour_does_not_falsely_trigger_mixed_other(self):
        # Four +1% ticks inside one solo active hour must aggregate into one +4% hour delta, never 4x inflated calibration.
        pts = [
            [(H - 3) * 3600 + 300, 0],
            [(H - 3) * 3600 + 600, 1],
            [(H - 3) * 3600 + 900, 2],
            [(H - 3) * 3600 + 1200, 3],
            [(H - 3) * 3600 + 1500, 4],
            [(H - 2) * 3600 + 300, 4],
            [(H - 2) * 3600 + 900, 8],
            [(H - 1) * 3600 + 300, 8],
            [(H - 1) * 3600 + 900, 9],
        ]
        usage_cost = {
            "hourly": [
                [H - 3, 20_000_000, 20.0, True],
                [H - 2, 20_000_000, 20.0, True],
                [H - 1, 3_000_000, 3.0, True],  # lower-cost solo hour (+1%)
            ]
        }
        attr = quota_split.attribute(
            used_percent=9,
            window_minutes=10080,
            reset_at=RESET,
            history_points=pts,
            usage_cost=usage_cost,
            now=NOW,
            shared=False,
        )
        self.assertIsNone(attr)

    def test_peer_report_overrides_delta_estimate(self):
        usage_cost = {"hourly": [[H - 1, 30_000_000, 12.0, True]]}
        peer = {"observed_at": dt.datetime.fromtimestamp(NOW - 60, tz=dt.timezone.utc).isoformat(), "tokens": 10_000_000, "label": "Family"}
        attr = quota_split.attribute(
            used_percent=40,
            window_minutes=10080,
            reset_at=RESET,
            history_points=[],
            usage_cost=usage_cost,
            now=NOW,
            shared=True,
            peer_report=peer,
        )
        self.assertEqual(attr["basis"], "peer_reported")
        self.assertEqual(attr["local_percent"], 30.0)
        self.assertEqual(attr["other_percent"], 10.0)
        self.assertEqual(attr["other_tokens"], 10_000_000)
        self.assertEqual(quota_split.summary_line(attr), "This Mac 30% (30M) · Family 10% (10M)")

    def test_solo_plan_with_zero_other_returns_none(self):
        pts = [[(H - 1) * 3600 + 60, 0], [(H - 1) * 3600 + 1800, 5]]
        usage_cost = {"hourly": [[H - 1, 10_000_000, 5.0, True]]}
        self.assertIsNone(quota_split.attribute(
            used_percent=5, window_minutes=10080, reset_at=RESET,
            history_points=pts, usage_cost=usage_cost, now=NOW, shared=False,
        ))

    def test_shared_plan_splits_concurrent_hours_and_isolates_tier_upgrade(self):
        # Old pre-upgrade window (10 days ago): 3M tokens per 1% (1x tier).
        old_h = H - 240
        pts = [
            [(old_h - 2) * 3600 + 60, 0], [(old_h - 2) * 3600 + 1800, 5],
            [(old_h - 1) * 3600 + 60, 5], [(old_h - 1) * 3600 + 1800, 10],
            # Current window (20x tier): 60M tokens per 1% on solo hours H-6, H-5, H-4, H-3.
            [(H - 6) * 3600 + 60, 0], [(H - 6) * 3600 + 1800, 2],
            [(H - 5) * 3600 + 60, 2], [(H - 5) * 3600 + 1800, 5],
            [(H - 4) * 3600 + 60, 5], [(H - 4) * 3600 + 1800, 8],
            [(H - 3) * 3600 + 60, 8], [(H - 3) * 3600 + 1800, 10],
            # Concurrent shared hours H-2 and H-1: Mac barely active (6M tokens ~ 0.1%), quota jumps +5% each.
            [(H - 2) * 3600 + 60, 10], [(H - 2) * 3600 + 1800, 15],
            [(H - 1) * 3600 + 60, 15], [(H - 1) * 3600 + 1800, 20],
        ]
        usage_cost = {
            "hourly": [
                [old_h - 2, 15_000_000, 5.0, True],
                [old_h - 1, 15_000_000, 5.0, True],
                [H - 6, 120_000_000, 20.0, False],
                [H - 5, 180_000_000, 30.0, False],
                [H - 4, 180_000_000, 30.0, False],
                [H - 3, 120_000_000, 20.0, False],
                [H - 2, 6_000_000, 1.0, False],
                [H - 1, 6_000_000, 1.0, False],
            ]
        }
        attr = quota_split.attribute(
            used_percent=20,
            window_minutes=10080,
            reset_at=RESET,
            history_points=pts,
            usage_cost=usage_cost,
            now=NOW,
            shared=True,
            label="Other / family",
        )
        self.assertIsNotNone(attr)
        # Solo hours ~10% + 0.2% local during H-2/H-1 -> ~10.2% local, ~9.8% other (NOT 0% other!).
        self.assertAlmostEqual(attr["local_percent"], 10.2, delta=0.5)
        self.assertAlmostEqual(attr["other_percent"], 9.8, delta=0.5)
        self.assertIsNotNone(attr["other_tokens_est"])
        self.assertGreater(attr["other_tokens_est"], 500_000_000)

    def test_agy_s_suffix_pricing_resolves_base_model(self):
        self.assertIn("-s", fleetctl.native_usage.AGY_COST_SUFFIXES)

    def test_subscription_renewals_roll_forward_and_expose_tray_summary(self):
        roster = {
            "quota_pools": {
                "claude": {"plan": {"name": "Claude Max", "billing": "subscription", "price": 180, "currency": "GBP", "renewal": "2026-11-25"}},
                "codex": {"plan": {"name": "ChatGPT Pro", "billing": "subscription", "price": 200, "currency": "USD"}},
                "opencode-go": {"plan": {"name": "OpenCode Go", "billing": "subscription", "price": 10, "currency": "USD"}},
            }
        }
        overview = {
            "pools": [
                {"pool": "codex", "billing": {"renews_at": "2027-01-04T10:58:38Z"}, "limits": []},
                {"pool": "opencode-go", "limits": [{"kind": "window", "name": "monthly", "minutes": 43200, "reset_at": "2026-12-17T09:35:45Z"}]},
            ],
            "subscriptions": [],
        }
        now = dt.datetime(2026, 12, 13, 10, 0, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            ledger = subscriptions.view(Path(td) / "subscriptions.json", roster, overview, now=now)
        by_id = {row["id"]: row for row in ledger["subscriptions"]}
        self.assertEqual(by_id["claude"]["next_renewal"], "2026-12-25")
        self.assertEqual(by_id["claude"]["renews_in_days"], 12)
        self.assertEqual(by_id["codex"]["next_renewal"], "2027-01-04")
        self.assertEqual(by_id["codex"]["renews_in_days"], 22)
        self.assertEqual(by_id["opencode-go"]["next_renewal"], "2026-12-17")
        self.assertEqual(by_id["opencode-go"]["renews_in_days"], 4)
        tray = subscriptions.tray_summary(ledger)
        tray_by_id = {row["id"]: row for row in tray["plans"]}
        self.assertEqual(tray_by_id["opencode-go"]["renews_on"], "2026-12-17")
        self.assertEqual(tray_by_id["opencode-go"]["renews_in_days"], 4)


class IdleWindowsAndMultiAccountTests(unittest.TestCase):
    def test_stale_antigravity_3p_keeps_idle_windows_in_overview_and_glance(self):
        now = dt.datetime(2026, 12, 11, 15, 30, tzinfo=dt.timezone.utc)
        stale_obs = fleetctl.iso(now - dt.timedelta(minutes=25))  # older than ttl_s=300
        roster = {
            "schema_version": 3, "lanes": [], "catalogue_only": [], "routing": {"roles": {}},
            "quota_pools": {
                "antigravity-3p": {
                    "label": "Antigravity · Claude and GPT",
                    "plan": {"name": "Google AI Ultra", "billing": "subscription"},
                    "quota_refresh": {"oracle": "command", "command": ["true"], "ttl_s": 300},
                }
            },
        }
        runtime = {
            "quota_snapshots": {
                "antigravity-3p": {
                    "available": True,
                    "source": "antigravity-cli",
                    "observed_at": stale_obs,
                    "windows": {},
                    "idle_windows": {
                        "antigravity-quota-summary-3p-5h": {"used_percent": 0, "window_minutes": 300, "reset_unknown": True, "label": "Claude/GPT 5-hour"},
                        "antigravity-quota-summary-3p-weekly": {"used_percent": 0, "window_minutes": 10080, "reset_unknown": True, "label": "Claude/GPT weekly"},
                    },
                }
            }
        }
        with tempfile.TemporaryDirectory() as td:
            ov = fleetctl.fleet_overview(roster, runtime, Path(td), now)
            gl = fleetctl.glance_payload(Path(td) / "o.json", roster, ov, None, state_dir=Path(td))
        pool = next(p for p in gl["pools"] if p["pool"] == "antigravity-3p")
        self.assertEqual([l["title"] for l in pool["limits"]], ["5-hour", "Weekly"])
        self.assertEqual([l["used_percent"] for l in pool["limits"]], [0, 0])

    def test_secondary_antigravity_account_pools_and_subscription_grouping(self):
        agy_acct = _load_script("agy-account")
        entries = agy_acct.pool_entries(
            "second.user@example.com", "second-user", "second.user",
            "/usr/local/bin/agy", SCRIPTS / "agy-plan-gauge.py", Path("/tmp/agy-second"),
        )
        self.assertIn("antigravity-second-user-gemini", entries)
        self.assertIn("antigravity-second-user-3p", entries)
        self.assertIn("--home", entries["antigravity-second-user-gemini"]["quota_refresh"]["command"])
        roster = {"quota_pools": entries}
        subs = subscriptions.defaults(roster)
        self.assertIn("antigravity-second-user", subs)
        self.assertEqual(sorted(subs["antigravity-second-user"]["pools"]),
                         ["antigravity-second-user-3p", "antigravity-second-user-gemini"])
        self.assertEqual(fleetctl.tab_for_pool("antigravity-second-user-gemini"), "antigravity-second-user")


if __name__ == "__main__":
    unittest.main()
