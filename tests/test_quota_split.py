import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import quota_split


NOW = dt.datetime(2026, 12, 11, 15, 0, tzinfo=dt.timezone.utc).timestamp()
RESET = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.timezone.utc).isoformat().replace("+00:00", "Z")


def h(hours_ago: int) -> int:
    return int((NOW - hours_ago * 3600) // 3600)


class QuotaSplitTests(unittest.TestCase):
    def test_idle_mac_quota_jump_attributes_100pct_to_other_and_estimates_tokens(self):
        # Prior week had solo Mac activity so we calibrate ~10M tokens per 1%.
        history = [
            [NOW - 10 * 86400, 0],
            [NOW - 10 * 86400 + 1800, 5],
            [NOW - 9 * 86400, 5],
            [NOW - 9 * 86400 + 1800, 10],
            # Current weekly window (started 3h ago at 12:00 UTC): Mac ran 8%, then went idle while shared user ran +12% -> 20%.
            [NOW - 2.5 * 3600, 0],
            [NOW - 2 * 3600, 8],
            [NOW - 1 * 3600, 8],
            [NOW - 0.5 * 3600, 20],
        ]
        hourly = [
            [h(10 * 24), 50_000_000, 15.0],
            [h(9 * 24), 50_000_000, 15.0],
            [h(2), 80_000_000, 24.0],
            [h(1), 0, 0.0],
        ]
        attr = quota_split.attribute(
            used_percent=20,
            window_minutes=10080,
            reset_at=RESET,
            history_points=history,
            usage_cost={"hourly": hourly},
            now=NOW,
            shared=True,
            label="Other / family",
        )
        self.assertIsNotNone(attr)
        self.assertEqual(attr["local_percent"], 8.0)
        self.assertEqual(attr["other_percent"], 12.0)
        self.assertEqual(attr["local_tokens"], 80_000_000)
        self.assertEqual(attr["other_tokens_est"], 120_000_000)
        self.assertEqual(attr["basis"], "quota_deltas")
        line = quota_split.summary_line(attr)
        self.assertIn("This Mac 8% (80M)", line)
        self.assertIn("Other / family 12% (~120M est.)", line)

    def test_pure_local_use_on_non_shared_pool_returns_none(self):
        history = [[NOW - 2 * 3600, 0], [NOW - 1 * 3600, 10]]
        hourly = [[h(2), 50_000_000, 15.0]]
        attr = quota_split.attribute(
            used_percent=10,
            window_minutes=10080,
            reset_at=RESET,
            history_points=history,
            usage_cost={"hourly": hourly},
            now=NOW,
            shared=False,
        )
        self.assertIsNone(attr)

    def test_peer_reported_exact_tokens_override_delta_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            peer_dir = state / "peer-usage"
            peer_dir.mkdir()
            (peer_dir / "antigravity-gemini.json").write_text(json.dumps({
                "observed_at": dt.datetime.fromtimestamp(NOW - 300, dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                "label": "Family member",
                "windows": {"antigravity-quota-summary-gemini-weekly": {"tokens": 60_000_000}},
            }))
            peer = quota_split.load_peer_usage(state, "antigravity-gemini", NOW)
            attr = quota_split.attribute(
                used_percent=20,
                window_minutes=10080,
                reset_at=RESET,
                history_points=[],
                usage_cost={"hourly": [[h(2), 40_000_000, 12.0]]},
                now=NOW,
                shared=True,
                peer_report=peer,
                window_name="antigravity-quota-summary-gemini-weekly",
            )
            self.assertEqual(attr["basis"], "peer_reported")
            self.assertEqual(attr["local_percent"], 8.0)
            self.assertEqual(attr["other_percent"], 12.0)
            self.assertEqual(attr["other_tokens"], 60_000_000)
            self.assertIn("Family member 12% (60M)", quota_split.summary_line(attr))

    def test_mixed_interval_splits_excess_when_calibrated(self):
        # Solo calibration: $3.00 per 1% across 3 prior jumps.
        history = [
            [NOW - 6 * 86400, 0], [NOW - 6 * 86400 + 1800, 4],
            [NOW - 5 * 86400, 4], [NOW - 5 * 86400 + 1800, 8],
            [NOW - 4 * 86400, 8], [NOW - 4 * 86400 + 1800, 12],
            # Current window: +10% jump while Mac only spent $6 (~2% worth).
            [NOW - 2 * 3600, 0], [NOW - 1 * 3600, 10],
        ]
        hourly = [
            [h(6 * 24), 40_000_000, 12.0],
            [h(5 * 24), 40_000_000, 12.0],
            [h(4 * 24), 40_000_000, 12.0],
            [h(2), 20_000_000, 6.0],
        ]
        attr = quota_split.attribute(
            used_percent=10,
            window_minutes=10080,
            reset_at=RESET,
            history_points=history,
            usage_cost={"hourly": hourly},
            now=NOW,
            shared=True,
        )
        self.assertEqual(attr["local_percent"], 2.0)
        self.assertEqual(attr["other_percent"], 8.0)


if __name__ == "__main__":
    unittest.main()
