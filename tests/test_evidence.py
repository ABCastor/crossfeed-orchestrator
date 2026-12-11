"""Synthetic publisher and mechanically checked outcome evidence, without IO to providers."""
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import evidence
import selector

SPEC = importlib.util.spec_from_file_location("selector_test_market", ROOT / "scripts/market-refresh.py")
market = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(market)
READ_ON = "2026-10-02T10:00:00Z"


def overlay():
    return {"effort": {"synthetic-model": {"levels": {"codex": ["low", "high"]}, "default": "high"}}, "lanes": []}


def catalog(metrics=None):
    return {"fetched_at": READ_ON, "artificial_analysis": {"synthetic-model": {"levels": {
        "high": {"id": "synthetic-high", "effort": "high", "release_date": "2026-09-01",
                 "evaluations": metrics or {"terminalbench_v4_0": .8},
                 "price_1m_input": 2, "price_1m_output": 4}}}}}


def cell(result, level="high"):
    return next(row for row in result["rows"] if row["model_key"] == "synthetic-model" and row["level"] == level)


class EvidenceTests(unittest.TestCase):
    def test_standardized_effort_cost_increases_for_every_multi_effort_model(self):
        # Include priced, request-tariff and unsupported-tariff routes.
        harnesses = {"codex": "codex", "claude": "claude", "antigravity-gemini": "agy",
                     "opencode-go": "opencode", "github-copilot-student": "copilot"}
        levels = ["low", "medium", "high", "xhigh", "max"]
        models = {pool: {"levels": {harness: levels}} for pool, harness in harnesses.items()}
        priced = {pool: {"levels": {"high": {"effort": "high", "price_1m_input": 2,
                                               "price_1m_output": 10}}}
                  for pool in models if pool != "github-copilot-student"}
        data = evidence.build_evidence({"effort": models}, {"artificial_analysis": priced}, [], READ_ON)
        for pool in models:
            with self.subTest(pool=pool):
                rows = {r["level"]: r for r in data["rows"] if r["model_key"] == pool}
                costs = [selector._task_cost({}, {"pool": pool, "model_key": pool, "run_as": pool,
                                                  "level": level}, rows[level], {}, None)[0] for level in levels]
                for key in ("effort_units", "penalty_percent") + (("estimated_usd",) if pool in priced else ()):
                    values = [cost[key] for cost in costs]
                    self.assertTrue(all(a < b for a, b in zip(values, values[1:])), (key, values))
                times = [rows[level]["effort_estimate"]["latency_s"] for level in levels]
                self.assertEqual(sorted(set(times)), times)

    def test_published_effort_and_local_tokens_remain_distinguishable(self):
        roster = overlay()
        roster["policy"] = {"evidence": {"effort_output_tokens": {"synthetic-model": {
            "source": "synthetic-benchmark", "read_on": READ_ON, "output_tokens_per_task": {"low": 20, "high": 100}}}}}
        records = [{"run_id": "run", "model": "synthetic-model", "effort": "high",
                    "tokens": {"input": 4000, "output": 1100}}]
        data = evidence.build_evidence(roster, catalog(), records, READ_ON)
        self.assertEqual(cell(data)["tokens_per_task"]["out"], 1100)
        self.assertEqual(cell(data, "low")["effort_estimate"]["tokens_per_task"]["out"], 300)
        self.assertEqual(cell(data)["effort_estimate"]["published_output_tokens"], 100)
        fallback = evidence.build_evidence(overlay(), catalog(), records, READ_ON)
        self.assertEqual(cell(fallback)["effort_estimate"]["basis"], "local_tokens")

    def test_aa_free_feed_collects_all_pages_and_keeps_measurement_units(self):
        def response(page, level, **extra):
            return io.BytesIO(json.dumps({"tier": "free", "intelligence_index_version": 5,
                "pagination": {"page": page, "page_size": 200, "total_pages": 2, "has_more": page == 1},
                "data": [{"id": level, "slug": "synthetic-model-" + level, **extra}]}).encode())

        high = response(2, "high", performance={"median_time_to_first_answer_token_seconds": 7},
                        performance_v3={"mean_time_to_first_answer_token_seconds": 9})
        with mock.patch.dict(os.environ, {"AA_API_KEY": "fixture"}), \
             mock.patch.object(market.urllib.request, "urlopen", side_effect=[response(1, "low"), high]) as fetch:
            variants = market.fetch_artificial_analysis({"synthetic-model": ["syntheticmodel"]})["synthetic-model"]["levels"]
        self.assertEqual([c.args[0].full_url for c in fetch.call_args_list], [
            f"https://artificialanalysis.ai/api/v2/language/models/free?page={page}&page_size=200" for page in (1, 2)])
        self.assertEqual(set(variants), {"low", "high"})
        self.assertEqual(variants["high"]["index_version"], 5)
        self.assertEqual(variants["high"]["ttfa_s"], 7)
        self.assertEqual(variants["high"]["performance_v3"]["mean_time_to_first_answer_token_seconds"], 9)
        self.assertIsNone(variants["low"]["ttfa_s"])

        # From 10 Dec 2026 AA returns null for v2 performance fields; v3 means populate ttfa_s and tps.
        v3_only = response(1, "high",
                           performance={"median_output_tokens_per_second": None,
                                        "median_time_to_first_answer_token_seconds": None},
                           performance_v3={"mean_output_tokens_per_second": 105,
                                           "mean_time_to_first_answer_token_seconds": 53.35})
        v3_only_payload = json.loads(v3_only.getvalue().decode())
        v3_only_payload["pagination"] = {"page": 1, "page_size": 200, "total_pages": 1, "has_more": False}
        with mock.patch.dict(os.environ, {"AA_API_KEY": "fixture"}), \
             mock.patch.object(market.urllib.request, "urlopen",
                               return_value=io.BytesIO(json.dumps(v3_only_payload).encode())):
            v3_variants = market.fetch_artificial_analysis({"synthetic-model": ["syntheticmodel"]})["synthetic-model"]["levels"]
        self.assertEqual(v3_variants["high"]["ttfa_s"], 53.35)
        self.assertEqual(v3_variants["high"]["median_tokens_per_second"], 105)

        with mock.patch.dict(os.environ, {"AA_API_KEY": "fixture"}), \
             mock.patch.object(market.urllib.request, "urlopen", side_effect=[response(1, "low"), response(1, "high")]):
            self.assertEqual(market.fetch_artificial_analysis({"synthetic-model": ["syntheticmodel"]}), {},
                             "a repeated page must not return a partial leaderboard")

    def test_aicharts_extract_and_live_terminal_bench_priority(self):
        raw = json.dumps({
            "schemaVersion": 2,
            "updatedAt": "2026-12-08T18:29:02Z",
            "releases": [{
                "slug": "synthetic-model",
                "name": "Synthetic Model",
                "releaseDate": "2026-11-18",
                "terminalBench": {
                    "version": "4.1", "agent": "Antigravity CLI", "effort": "high",
                    "accuracy": 61.21, "ci95": 2.85, "trials": 330,
                    "sourceUrl": "https://example.invalid/tb41.json",
                },
                "epoch": [{"benchmark": "gpqaDiamond", "effort": "high", "score": 96.3}],
                "gameBench": [{"effort": "high", "score": 95.0, "costPerProgramUsd": 0.4}],
            }],
        })
        extracted = market.extract_aicharts(raw, {"synthetic-model": ["syntheticmodel"]})
        self.assertIn("synthetic-model", extracted)
        self.assertEqual(extracted["synthetic-model"]["terminal_bench"]["accuracy"], 61.21)
        cat = catalog({"artificial_analysis_intelligence_index": 62})
        cat["aicharts"] = extracted
        data = evidence.build_evidence(overlay(), cat, [], READ_ON)
        tb_sources = [s for s in cell(data)["sources"] if s["mapping"] == "aa_terminal"]
        self.assertEqual(len(tb_sources), 1)
        self.assertEqual(tb_sources[0]["source"], "terminal_bench")
        self.assertEqual(tb_sources[0]["value"], 61.21)
        self.assertEqual(tb_sources[0]["url"], "https://example.invalid/tb41.json")

    def test_aa_fetch_preserves_all_variants_ids_dates_and_evaluations(self):
        metrics = {"artificial_analysis_intelligence_index": 65, "artificial_analysis_coding_index": 75,
                   "terminalbench_v4_0": .8, "tau2": .7, "lcr": .6, "ifbench": .9, "future_eval": .123}
        raw = {"pagination": {"page": 1, "total_pages": 1, "has_more": False},
               "data": [{"id": "fixture-" + level, "slug": "synthetic-model-" + level,
                          "name": "Synthetic " + level, "release_date": "2026-09-01",
                          "evaluations": metrics, "pricing": {"price_1m_input_tokens": 2, "price_1m_output_tokens": 4}}
                         for level in ("low", "high")]}
        with mock.patch.dict(os.environ, {"AA_API_KEY": "synthetic-not-a-secret"}), \
             mock.patch.object(market.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(raw).encode())):
            result = market.fetch_artificial_analysis({"synthetic-model": ["syntheticmodel"]})
        self.assertEqual(set(result["synthetic-model"]["levels"]), {"low", "high"})
        self.assertEqual(len(result["synthetic-model"]["variants"]), 2)
        for row in result["synthetic-model"]["variants"]:
            self.assertEqual(row["evaluations"], metrics)
            self.assertEqual(row["release_date"], "2026-09-01")
            self.assertEqual(row["id"], "fixture-" + row["effort"])

    def test_fraction_and_percent_maps_have_same_quality_and_source_metadata(self):
        fractional = {"terminalbench_v4_0": .8, "tau2": .7, "lcr": .6, "ifbench": .9}
        percent = {key: value * 100 for key, value in fractional.items()}
        first = cell(evidence.build_evidence(overlay(), catalog(fractional), [], READ_ON))
        second = cell(evidence.build_evidence(overlay(), catalog(percent), [], READ_ON))
        for family in evidence.FAMILIES:
            self.assertAlmostEqual(first["q"][family]["mean"], second["q"][family]["mean"])
        self.assertEqual({s["metric"] for s in first["sources"]}, set(fractional))
        self.assertTrue(all(s["id"] == "synthetic-high" and s["release_date"] == "2026-09-01" for s in first["sources"]))
        self.assertTrue(all(s["assumption"] and s["heuristic"] for s in first["sources"]))

    def test_missing_level_is_unknown_without_borrowing_another_level_mean(self):
        result = evidence.build_evidence(overlay(), catalog(), [], READ_ON)
        high, low = cell(result), cell(result, "low")
        self.assertGreater(high["q"]["coding-agent"]["mean"], .5)
        for family in evidence.FAMILIES:
            self.assertEqual(low["q"][family]["mean"], .5)
            self.assertGreaterEqual(low["q"][family]["sd"], .15)
            self.assertEqual(low["q"][family]["n_sources"], 0)
            self.assertTrue(low["q"][family]["unknown"])
            self.assertEqual(low["q"][family]["sources"], [])
        self.assertFalse(any("interpolated" in flag for flag in low["flags"]))

    def test_mechanical_pass_and_fail_update_beta_but_wrapper_success_does_not(self):
        records = [{"run_id": "transport", "model": "synthetic-model", "effort": "low", "role": "implementation", "status": "ok", "returncode": 0},
                   {"run_id": "pass", "model": "synthetic-model", "effort": "low", "role": "implementation", "outcome": {"mechanically_verified": True, "passed": True}},
                   {"run_id": "fail", "model": "synthetic-model", "effort": "low", "role": "implementation", "outcome": {"mechanically_verified": True, "passed": False}}]
        row = cell(evidence.build_evidence(overlay(), {}, records, READ_ON), "low")
        self.assertEqual(row["own"]["coding-agent"], {"passes": 1, "trials": 2})
        self.assertAlmostEqual(row["q"]["coding-agent"]["mean"], .5)
        self.assertLess(row["q"]["coding-agent"]["sd"], (1 / 12) ** .5)
        pass_only = cell(evidence.build_evidence(overlay(), {}, records[:2], READ_ON), "low")
        self.assertAlmostEqual(pass_only["q"]["coding-agent"]["mean"], 2 / 3)

    def test_linked_identity_telemetry_and_afk_proof_count_one_trial(self):
        identity = {"schema": "crossfeed-model-run/v1", "run_id": "run-1", "selected_model": "synthetic-model", "effort": "low", "role": "implementation", "status": "ok"}
        telemetry = {"schema": "opencode-run-usage/v2", "run_id": "run-1", "afk_attempt_id": "attempt-1", "model": "synthetic-model", "effort": "low",
                     "tokens": {"input": 123, "output": 456}, "duration_ms": 9000, "ttfa_s": 9}
        proof = {"schema": "afk-attempt/v1", "attempt_id": "attempt-1", "model": "synthetic-model", "effort": "low", "role": "implementation",
                 "result": "verified", "failure_class": None, "proof": {"returncode": 0, "output_sha256": "synthetic-hash"}}
        records = [identity, telemetry, proof, copy.deepcopy(proof)]
        row = cell(evidence.build_evidence(overlay(), {}, records, READ_ON), "low")
        self.assertEqual(row["own"]["coding-agent"], {"passes": 1, "trials": 1})
        self.assertAlmostEqual(row["q"]["coding-agent"]["mean"], 2 / 3)
        self.assertEqual(row["tokens_per_task"], {"in": 123, "out": 456})
        self.assertEqual(row["latency_s"], 9)
        direct = cell(evidence.build_evidence(overlay(), {}, [dict(identity, outcome={"mechanically_verified": True, "passed": True})], READ_ON), "low")
        self.assertEqual(direct["own"]["coding-agent"], {"passes": 1, "trials": 1})

    def test_external_posterior_moves_with_mechanical_outcomes(self):
        baseline = cell(evidence.build_evidence(overlay(), catalog(), [], READ_ON))["q"]["coding-agent"]["mean"]
        for passed in (True, False):
            records = [{"run_id": "mechanical", "model": "synthetic-model", "effort": "high", "family": "coding-agent",
                        "outcome": {"mechanically_verified": True, "passed": passed}}]
            updated = cell(evidence.build_evidence(overlay(), catalog(), records, READ_ON))["q"]["coding-agent"]["mean"]
            self.assertGreater(updated, baseline) if passed else self.assertLess(updated, baseline)

    def test_verified_evidence_limits_and_completion_latency_survive_refresh(self):
        flags = ['coverage_incomplete', 'calibration_unmeasured', 'model_identity_unconfirmed',
                 'synthetic_coding_only', 'model_harness_specific']
        record = {'run_id': 'limited-proof', 'model': 'synthetic-model', 'effort': 'high',
                  'family': 'coding-agent', 'completion_time_s': 340.8,
                  'outcome': {'mechanically_verified': True, 'passed': True},
                  'evidence_flags': flags + ['untrusted-payload', {'invalid': 'flag'}]}
        row = cell(evidence.build_evidence(overlay(), {}, [record], READ_ON))
        self.assertTrue(set(flags) <= set(row['flags']))
        self.assertNotIn('untrusted-payload', row['flags'])
        self.assertEqual(row['latency_s'], 340.8)
        self.assertIn('latency_completion_measured', row['flags'])
        record.pop('outcome')
        row = cell(evidence.build_evidence(overlay(), {}, [record], READ_ON))
        self.assertTrue(set(flags).isdisjoint(row['flags']))

    def test_ambiguous_variants_never_become_a_measured_point(self):
        data = catalog()
        original = data["artificial_analysis"]["synthetic-model"]["levels"]["high"]
        data["artificial_analysis"]["synthetic-model"]["levels"]["high"] = {"ambiguous": True, "variants": [original, dict(original, id="different", evaluations={"terminalbench_v4_0": .2})]}
        row = cell(evidence.build_evidence(overlay(), data, [], READ_ON))
        self.assertIn("ambiguous_variants", row["flags"])
        self.assertTrue(row["q"]["coding-agent"]["unknown"])
        self.assertGreaterEqual(row["q"]["coding-agent"]["sd"], .15)

    def test_measured_token_latency_and_api_equivalent_price_flags(self):
        records = [{"run_id": "a", "model": "synthetic-model", "effort": "high", "tokens": {"input": 100, "output": 200}, "duration_ms": 1000, "ttfa_s": 1},
                   {"run_id": "b", "model": "synthetic-model", "effort": "high", "tokens": {"input": 300, "output": 600}, "duration_ms": 3000, "ttfa_s": 3}]
        result = evidence.build_evidence(overlay(), catalog(), records, READ_ON)
        row = cell(result)
        self.assertEqual(row["tokens_per_task"], {"in": 200, "out": 400})
        self.assertEqual(row["latency_s"], 2)
        self.assertEqual(row["price_1m"], {"in": 2, "out": 4})
        self.assertTrue({"tokens_in_measured", "tokens_out_measured", "latency_measured", "price_api_equivalent_estimated"} <= set(row["flags"]))
        self.assertTrue({"tokens_in_estimated", "latency_estimated", "price_unknown"} <= set(cell(result, "low")["flags"]))

    def test_arena_absence_skips_cleanly_and_json_attaches_only_exact_level(self):
        self.assertFalse(evidence.load_lmarena()["available"])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "arena.json"
            path.write_text(json.dumps({"rows": [{"model": "synthetic-model", "level": "low", "elo": 1200}]}))
            arena = evidence.load_lmarena(path)
            self.assertTrue(arena["available"])
            self.assertEqual(arena["license"], "CC-BY")
            result = evidence.build_evidence(overlay(), {"lmarena": arena}, [], READ_ON)
            self.assertGreater(cell(result, "low")["q"]["visual"]["mean"], .5)
            self.assertTrue(cell(result)["q"]["visual"]["unknown"])
            self.assertTrue(cell(result, "low")["q"]["reasoning"]["unknown"])
            self.assertFalse(evidence.load_lmarena(Path(d) / "missing.json")["available"])

    def test_write_evidence_ignores_torn_ledger_and_publishes_json(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            state.joinpath("runs.jsonl").write_text('{"torn":\n' + json.dumps({"model": "synthetic-model", "effort": "low", "role": "implementation", "outcome": {"mechanically_verified": True, "passed": True}}) + "\n")
            result = evidence.write_evidence(state, overlay(), catalog())
            self.assertEqual(json.loads((state / "evidence/levels.json").read_text()), result)
            self.assertEqual(cell(result, "low")["own"]["coding-agent"]["trials"], 1)


if __name__ == "__main__":
    unittest.main()
