"""An early authenticated refill is different from a generically healthy gauge."""
import unittest
from unittest.mock import patch
from scripts import fleetctl as f

NOW = f.parse_iso("2026-12-01T10:00:00Z")
UNTIL = "2026-12-03T09:13:49Z"
W = "antigravity-quota-summary-gemini-weekly"


def pair(source, name):
    old = {"source": source, "available": True, "observed_at": "2026-12-01T06:16:34Z",
           "windows": {name: {"used_percent": 100, "reset_at": UNTIL, "window_minutes": 10080}}}
    fresh = {"source": source, "available": True, "observed_at": f.iso(NOW), "windows": {},
             "idle_windows": {name: {"used_percent": 0, "window_minutes": 10080}},
             "provider_used_percent": {name: 0}}
    circuit = {"source": "explicit-run-error", "limit_name": "individual quota" if name == W else "weekly",
               "opened_at": "2026-11-28T19:52:05Z", "until": "2026-12-03T09:13:49.326689Z"}
    return {"quota_snapshots": {"p": old}, "pool_circuits": {"p": circuit}}, fresh


class ExternalResetTests(unittest.TestCase):
    def commit(self, runtime, fresh):
        with patch.object(f, "utc_now", return_value=NOW):
            return f._commit_gauge(runtime, "p", fresh, f.iso(NOW), recover_circuit=False)

    def test_oauth_refill_replaces_old_full_window_and_its_correlated_refusal(self):
        for source, name in [(f.native_usage.AGY_OAUTH_SOURCE, W), (f.native_usage.CLAUDE_SOURCE, "weekly")]:
            with self.subTest(source=source):
                r, s = pair(source, name)
                self.assertEqual(self.commit(r, s), "refreshed")
                self.assertEqual(r["quota_snapshots"]["p"], s)
                self.assertNotEqual(f.current_pool_state(r, "p", NOW)[0], "EXHAUSTED")
                # A later refusal at the low reading is new evidence, not another reset.
                r["pool_circuits"]["p"] = {"until": UNTIL, "source": "explicit-run-error", "limit_name": "weekly",
                                           "opened_at": f.iso(NOW)}
                later = dict(s, observed_at="2026-12-01T10:00:01Z")
                self.commit(r, later)
                self.assertIn("p", r["pool_circuits"])

    def test_unrelated_individual_refusal_is_kept_but_measured_gauge_is_current(self):
        r, s = pair(f.native_usage.AGY_OAUTH_SOURCE, W)
        r["pool_circuits"]["p"]["until"] = "2026-12-02T03:04:05Z"
        self.assertEqual(self.commit(r, s), "refreshed")
        self.assertIn("p", r["pool_circuits"])
        self.assertEqual(r["quota_snapshots"]["p"]["idle_windows"][W]["used_percent"], 0)

    def test_missing_old_or_failed_evidence_cannot_reopen(self):
        for change in ({"available": False}, {"source": "antigravity-local"}, {"observed_at": "2026-11-30T00:00:00Z"},
                       {"idle_windows": {}, "provider_used_percent": {}}, {"provider_used_percent": {W: 99.9}}):
            r, s = pair(f.native_usage.AGY_OAUTH_SOURCE, W)
            self.commit(r, dict(s, **change))
            self.assertIn("p", r["pool_circuits"])

    def test_blocked_authenticated_reader_rechecks_soon_but_failure_keeps_backoff(self):
        r, _ = pair(f.native_usage.AGY_OAUTH_SOURCE, W)
        r["quota_snapshots"]["p"]["observed_at"] = "2026-12-01T09:59:25Z"
        r["quota_refresh_attempts"] = {"p": "2026-12-01T09:59:25Z"}
        self.assertTrue(f.snapshot_needs_refresh(r, "p", ttl_s=300, now=NOW))
        self.assertFalse(f.snapshot_needs_refresh(r, "p", ttl_s=300, now=f.parse_iso("2026-12-01T09:59:35Z")))
        r["quota_refresh_errors"] = {"p": {"consecutive_failures": 3}}
        self.assertFalse(f.snapshot_needs_refresh(r, "p", ttl_s=300, now=NOW))
