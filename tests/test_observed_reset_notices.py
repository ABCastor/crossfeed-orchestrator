"""Resets belong to the successful provider read, not whatever a menu happened to display."""
import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import fleetctl as f

NOW = f.parse_iso("2026-12-01T10:00:00Z")


def clock(seconds):
    return f.iso(NOW + dt.timedelta(seconds=seconds))


def snap(source, used, when, reset):
    row = {"used_percent": round(used), "window_minutes": 10080}
    if reset is not None:
        row["reset_at"] = clock(reset)
    return {"source": source, "available": True, "observed_at": clock(when),
            "windows": {"weekly": row} if reset is not None else {},
            "idle_windows": {} if reset is not None else {"weekly": row}, "reset_percent": {"weekly": used}}


class ObservedPlanResets(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.mode = {"limit_policy": {"mode": "notify"}}
        self.start = patch.object(f.panel_prefs, "load", side_effect=lambda: self.mode)
        self.start.start()
        self.addCleanup(self.start.stop)

    def commit(self, s, pool="p", at=None):
        with f.locked_runtime(self.state) as r:
            return f._commit_gauge(r, pool, s, at or s["observed_at"], recover_circuit=False)

    def notices(self, source, at=0):
        pool = {"pool": "p", "name": "Plan", "reading_source": source,
                "limits": [{"name": "weekly", "kind": "window", "title": "Weekly"}]}
        return f.plan_reset_notices([pool], self.state, NOW + dt.timedelta(seconds=at), self.mode)

    def test_each_managed_reader_reports_a_lightly_used_period_without_intermediate_glances(self):
        for i, source in enumerate(sorted(f.MEASURED_PLAN_READERS)):
            with self.subTest(source=source):
                t = 500 * i
                self.commit(snap(source, 12, t-90, t-10))
                self.commit(snap(source, 2, t, t+604800))
                notices = self.notices(source, t)
                self.assertEqual([n["id"] for n in notices], ["p:weekly:" + clock(t-10)])
                self.assertEqual(notices[-1]["body"], "2% used")
                self.assertEqual(notices, self.notices(source, t+1))

    def test_two_early_refills_against_one_deadline_are_two_events(self):
        s = f.native_usage.CLAUDE_SOURCE
        for used, when in [(100,-90), (0,-60), (100,-30), (0,0)]:
            self.commit(snap(s, used, when, 900 if used else None))
        ids = [row["id"] for row in self.notices(s)]
        self.assertEqual(ids, ["p:weekly:"+clock(-60), "p:weekly:"+clock(0)])

    def test_only_a_fresh_same_source_exact_transition_counts(self):
        s = f.native_usage.CLAUDE_SOURCE
        self.commit(snap(s,100,-90,900))
        for candidate, at in [(snap(s, .3,-60,None),None), (snap(s,0,-95,None),None),
                              (snap(s,0,-50,None),clock(500)), (snap("local-receipt",0,-30,None),None)]:
            self.commit(candidate, at=at)
        self.assertEqual(self.notices(s), [])

    def test_natural_event_uses_the_ended_period_even_if_two_clients_read_late(self):
        src = f.native_usage.CODEX_OAUTH_SOURCE
        for offset in (10, 70):
            r = {}
            f._remember_plan_resets(r,"p",snap(src,60,-90,-10),snap(src,2,offset,604800),clock(offset))
            self.assertEqual(list(r["observed_plan_resets"]),["p:weekly:"+clock(-10)])

    def test_already_found_legacy_notice_cannot_follow_a_changed_or_removed_meter(self):
        def pool(source,used,deadline):
            return {"pool":"p","reading_source":source,"limits":[{"kind":"window","name":"weekly",
                    "used_percent":used,"reset_at":clock(deadline)}]}
        def read(pools,seconds):
            return f.plan_reset_notices(pools,self.state,NOW+dt.timedelta(seconds=seconds),self.mode)
        read([pool("legacy-a",65,-10)],-20)
        self.assertEqual(len(read([pool("legacy-a",2,900)],0)),1)
        self.assertEqual(read([pool("legacy-b",2,900)],2),[])
        self.assertEqual(read([],3),[])

    def test_legacy_read_on_same_source_but_new_plan_only_sets_a_baseline(self):
        def read(plan,used,deadline,when):
            with f.locked_runtime(self.state) as r:
                r["quota_snapshots"] = {"p":dict(snap("legacy",used,when,deadline),plan=plan)}
            return f.plan_reset_notices([{"pool":"p","reading_source":"legacy","limits":[
                {"kind":"window","name":"weekly","used_percent":used,"reset_at":clock(deadline)}]}],
                self.state,NOW+dt.timedelta(seconds=when),self.mode)
        self.assertEqual(read("old",70,-10,-20),[])
        self.assertEqual(read("different",2,900,0),[])

    def test_quiet_discovery_is_not_announced_one_minute_after_unmute(self):
        s = f.native_usage.COPILOT_SOURCE
        self.commit(snap(s, .2,-90,-10))
        self.mode["limit_policy"]["mode"] = "quiet"
        self.commit(snap(s, 0,0,500))
        self.mode["limit_policy"]["mode"] = "notify"
        self.assertEqual(self.notices(s,60), [])

    def test_post_reset_month_may_already_be_more_used(self):
        s = f.native_usage.COPILOT_SOURCE
        self.commit(snap(s, .2,-90,-10))
        self.commit(snap(s, 2,0,500))
        self.assertEqual(len(self.notices(s)),1)

    def test_late_provider_rollover_survives_an_unchanged_post_deadline_read(self):
        s = f.native_usage.CODEX_OAUTH_SOURCE
        for used, when, reset in [(65,-90,-10),(65,0,-10),(2,40,604800)]:
            self.commit(snap(s,used,when,reset))
        self.assertEqual(len(self.notices(s,40)),1)

    def test_early_partial_reuse_requires_confirmed_inventory_not_expiry_or_omission(self):
        grant = {"left":1, "clears":["weekly"], "expires_at":clock(800)}
        for src in (f.native_usage.CLAUDE_SOURCE, f.native_usage.CODEX_OAUTH_SOURCE):
            for after, expired, expect in [({}, False, False), ({"resets":[]}, False, True),
                                          ({"resets":[]}, True, False)]:
                a = snap(src,96,-90,900)
                a["resets"] = [dict(grant, expires_at=clock(-10) if expired else clock(800))]
                b = dict(snap(src,2,0,1800), **after)
                r = {}
                f._remember_plan_resets(r,"p",a,b,clock(0))
                self.assertEqual(bool(r.get("observed_plan_resets")),expect,(src,after,expired))

    def test_account_switch_never_releases_the_old_run_refusal(self):
        s = f.native_usage.CLAUDE_SOURCE
        a, b = snap(s,100,-90,900),snap(s,0,0,None)
        a["account_binding"],b["account_binding"] = "first","second"
        r = {"quota_snapshots":{"p":a},"pool_circuits":{"p":{"source":"explicit-run-error","limit_name":"weekly",
            "opened_at":clock(-100),"until":clock(900)}}}
        f._commit_gauge(r,"p",b,clock(0),recover_circuit=True)
        self.assertIn("p",r["pool_circuits"])
        self.assertEqual(r["quota_snapshots"]["p"],b)
        self.assertFalse(r.get("observed_plan_resets"))

    def test_known_account_or_source_change_is_not_a_refill(self):
        for field in ("account_id","plan","origin"):
            with self.subTest(field=field):
                r = {}
                a,b = snap(f.native_usage.CLAUDE_SOURCE,100,-90,500),snap(f.native_usage.CLAUDE_SOURCE,0,0,None)
                a[field],b[field] = "one","two"
                f._remember_plan_resets(r,"p",a,b,clock(0))
                self.assertFalse(r.get("observed_plan_resets"))

    def test_elapsed_deadline_is_due_but_it_does_not_itself_emit_an_event(self):
        r = {"quota_snapshots":{"p":snap(f.native_usage.CODEX_OAUTH_SOURCE,28,-75,-5)}}
        self.assertTrue(f.snapshot_needs_refresh(r,"p",ttl_s=300,now=NOW))
        self.assertFalse(r.get("observed_plan_resets"))

    def test_alias_read_for_one_physical_bucket_is_not_two_notifications(self):
        s = f.native_usage.AGY_OAUTH_SOURCE
        old, fresh = snap(s,100,-90,900), snap(s,0,0,None)
        for pool in ["p","alias"]:
            self.commit(copy.deepcopy(old),pool)
            self.commit(copy.deepcopy(fresh),pool)
        runtime = f.load_json(self.state / "runtime.json", {})
        self.assertEqual(len(runtime["observed_plan_resets"]),1)
