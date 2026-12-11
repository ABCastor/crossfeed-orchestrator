#!/usr/bin/env python3
"""Host-local model/effort evidence. External scores are heuristic pass priors.

They are not measured task pass probabilities. Only explicit mechanical checks
update the Beta posterior. An unmeasured level never borrows another level's q.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
import statistics
import urllib.request
from pathlib import Path

FAMILIES = ("coding-agent", "review", "debug", "repo-qa", "reasoning", "extraction", "research", "visual", "writing")
try:
    from run_identity import FAMILY_BY_ROLE, canonical_model, dynamic_selector, registered_model
    from coding_benchmarks import (CODING_FAMILIES, CODING_FIELDS, TERMINAL_FIELDS, READ_ON as TB4_DATE,
                                   URL as TB4_URL, TERMINAL_BENCH_4, SNAPSHOT_TERMINAL_BENCH_4,
                                   AA_CLAUDE_55, AA_MODEL_PAGES)
except ModuleNotFoundError:
    from scripts.run_identity import FAMILY_BY_ROLE, canonical_model, dynamic_selector, registered_model
    from scripts.coding_benchmarks import (CODING_FAMILIES, CODING_FIELDS, TERMINAL_FIELDS, READ_ON as TB4_DATE,
                                           URL as TB4_URL, TERMINAL_BENCH_4, SNAPSHOT_TERMINAL_BENCH_4,
                                           AA_CLAUDE_55, AA_MODEL_PAGES)

# This is the single assumptions table. Weights are reliability * independence;
# each publisher contributes at most one prior-strength budget, not one per metric.
# None of these maps calibrate success on our tasks. Overlay overrides must carry
# their own assumption text and keep an explicit scale/map and family scope.
ASSUMPTIONS = {
    "unknown": {"alpha": 1.0, "beta": 1.0, "sd_floor": .15,
                "assumption": "No level-specific evidence: uniform Beta prior, no interpolation."},
    "aggregation": {"strength_per_source": 4.0, "external_sd_floor": .12,
                    "freshness_half_life_days": 90.0,
                    "assumption": "Correlated public metrics have weak pseudo-sample strength; age halves weight."},
    "estimates": {"tokens_in": 4000.0, "tokens_out": 1500.0, "latency_s": 120.0,
                  "assumption": "Fallback task size and duration are placeholders, never quota measurements."},
    "sources": {
        "aa_intelligence": {"source": "artificial_analysis", "metrics": ["artificial_analysis_intelligence_index", "intelligence_index"], "anchor": True,
                            "map": "linear", "scale": 100.0, "weight": .5,
                            "families": ["reasoning", "research"],
                            "assumption": "Composite intelligence transfers weakly to these task families."},
        "aa_coding": {"source": "artificial_analysis", "metrics": CODING_FIELDS,
                      "map": "linear", "scale": 100.0, "weight": .5,
                      "families": CODING_FAMILIES,
                      "assumption": "Coding index is an indirect prior; do not mix index revisions in a fit."},
        "aa_v5_coding_proxy": {"source": "artificial_analysis", "metrics": ["artificial_analysis_intelligence_index", "intelligence_index"],
                      "map": "linear", "scale": 100.0, "weight": .3, "families": CODING_FAMILIES,
                      "assumption": "AA v5 Intelligence is a weak coding predictor only after exact-cell TB4 calibration."},
        "aa_terminal": {"source": "artificial_analysis", "metrics": TERMINAL_FIELDS, "anchor": True,
                        "map": "fraction_or_percent", "weight": .8, "families": [*CODING_FAMILIES, "repo-qa"],
                        "assumption": "Terminal task success transfers heuristically; fractions or percentages accepted."},
        "aa_tau2": {"source": "artificial_analysis", "metrics": ["tau2", "tau2_bench", "tau2_bench_telecom"],
                    "map": "fraction_or_percent", "weight": .4, "families": ["coding-agent", "research"],
                    "assumption": "Tool-use benchmark transfers weakly to local agent work."},
        "aa_lcr": {"source": "artificial_analysis", "metrics": ["lcr", "aa_lcr"],
                   "map": "fraction_or_percent", "weight": .6, "families": ["reasoning", "repo-qa", "research"],
                   "assumption": "Long-context reasoning supplies indirect priors for repository and research reading."},
        "aa_ifbench": {"source": "artificial_analysis", "metrics": ["ifbench", "if_bench"], "anchor": True,
                       "map": "fraction_or_percent", "weight": .6, "families": ["extraction"],
                       "assumption": "Instruction-following transfers weakly to schema extraction."},
        "lmarena": {"source": "lmarena", "metrics": ["elo", "rating", "arena_score", "score"],
                    "map": "logistic", "center": 1000.0, "scale": 400.0, "weight": .25,
                    "families": ["visual"], "secondary": True,
                    "assumption": "Human preference Elo is a weak heuristic, not task correctness; exact levels only."},
    },
}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError):
        return None


def _date(value):
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _first_number(row, *fields):
    return next((value for field in fields if (value := _number(row.get(field))) is not None), None)


def load_lmarena(source=None):
    """Optional CC-BY leaderboard JSON/parquet; no package or URL is required.

    A configured URL must be a machine-readable export. No scraping or guessed
    endpoints. Parquet uses pandas only if already installed with its engine.
    """
    result = {"available": False, "rows": [], "license": "CC-BY", "reason": "not configured"}
    if not source:
        return result
    try:
        name = str(source)
        if name.startswith(("https://", "http://")):
            with urllib.request.urlopen(name, timeout=20) as response:
                raw = response.read()
        else:
            raw = Path(source).expanduser().read_bytes()
        if name.split("?", 1)[0].endswith(".parquet"):
            import pandas as pd  # Optional dependency, including its parquet engine.
            rows = pd.read_parquet(io.BytesIO(raw)).to_dict(orient="records")
        else:
            payload = json.loads(raw)
            rows = payload if isinstance(payload, list) else payload.get("rows", payload.get("data", []))
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("unsupported leaderboard shape")
        result.update(available=True, rows=rows, reason=None)
    except Exception as exc:  # Optional IO/format/dependency failures must not stop refresh.
        # No URL, credentials, local path or provider error body enters state/logs.
        result["reason"] = "optional source unavailable: " + type(exc).__name__
    return result


def _variants(entry):
    if not isinstance(entry, dict):
        return []
    if isinstance(entry.get("variants"), list):
        return entry["variants"]
    return [entry]


def served_snapshot(overlay, model):
    card = (overlay.get("model_cards") or {}).get(model, {})
    return card.get("served_snapshot") or next((lane["served_snapshot"]
        for lane in overlay.get("lanes", []) if lane.get("model_key") == model and lane.get("served_snapshot")), None)


def current_aa_variants(variants, overlay, model, *, snapshot=None):
    """Resolve served snapshot identity, then newest release within one level.

    Raw variants remain in the catalog. Equal-date conflicting rows stay
    ambiguous rather than letting input order select a benchmark silently.
    """
    served = snapshot or served_snapshot(overlay, model)
    candidates = []
    for row in variants:
        slug = str(row.get("slug") or "")
        snapshots = re.findall(r"(?:^|-)(\d{8}|\d{4})(?=-|$)", slug)
        if served:
            declared = str(served)
            compact = declared.replace("-", "")
            declared_dates = re.findall(r"(?:^|-)(\d{8}|\d{4})(?=-|$)", declared)
            release = str(row.get("release_date") or "").replace("-", "")
            if slug != declared and not any(s in declared_dates or s == compact or
                                            (s == compact[-4:] and release == compact) for s in snapshots):
                continue
            if not compact.isdigit():
                # A named snapshot identifies its stem too, not every preview
                # or unrelated alias that happens to carry the same date.
                effort_suffix = r"-(xhigh|max|ultra|medium|high|low|none|minimal|thinking|non-thinking)$"
                if re.sub(effort_suffix, "", slug) != re.sub(effort_suffix, "", declared):
                    continue
        elif snapshots:
            continue
        candidates.append(row)
    if not candidates:
        return []
    newest = max(str(row.get("release_date") or "") for row in candidates)
    # Exact duplicate payloads are not ambiguous measurements.
    unique = {json.dumps(row, sort_keys=True): row for row in candidates if str(row.get("release_date") or "") == newest}
    return list(unique.values())


def _records_by_task(records):
    """Link identity, telemetry, and proof by run/attempt ids before counting.

    A union is necessary: an identity can have only run_id, while telemetry also
    has afk_attempt_id and the mechanical proof has only attempt_id.
    """
    groups, aliases = {}, {}
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        keys = ["run:" + str(record["run_id"])] if record.get("run_id") else []
        keys += ["attempt:" + str(record[key]) for key in ("attempt_id", "afk_attempt_id") if record.get(key)]
        roots = {aliases[key] for key in keys if key in aliases}
        root = min(roots) if roots else index
        merged = []
        for other in roots:
            merged += groups.pop(other)
            for alias, target in list(aliases.items()):
                if target == other:
                    aliases[alias] = root
        groups.setdefault(root, []).extend(merged + [record])
        for key in keys:
            aliases[key] = root
    return list(groups.values())


def _mechanical_outcome(record):
    proof = record.get("proof") or {}
    # Existing AFK proof records provide the command exit and content hash. A
    # worker/transport failure with a passing proof is not a failed task trial.
    if record.get("attempt_kind") == "afk" or record.get("schema") == "afk-attempt/v1":
        code = proof.get("returncode")
        if type(code) is not int or not proof.get("output_sha256"):
            return None
        if record.get("result") == "verified" and code == 0 and not record.get("failure_class"):
            return True
        if record.get("result") == "failed" and code != 0:
            return False
    outcome = record.get("outcome") or {}
    if isinstance(outcome, dict) and outcome.get("mechanically_verified") is True and type(outcome.get("passed")) is bool:
        return outcome["passed"]
    return None


def _observations(overlay, records):
    lanes = {lane.get("lane_id"): lane for lane in overlay.get("lanes", [])}
    outcomes, telemetry = {}, {}
    for group in _records_by_task(records):
        # Proof metadata wins, then priced telemetry, then identity. No guessed
        # effort from today's default: it might differ from the effort that ran.
        proofs = [r for r in group if _mechanical_outcome(r) is not None]
        ordered = proofs + [r for r in group if r not in proofs]
        def first(key):
            return next((r[key] for r in ordered if r.get(key) is not None), None)
        lane = lanes.get(first("lane_id"), {})
        model = first("model_key") or first("model") or lane.get("model_key") or first("selected_model")
        level = first("effort") or first("level")
        if not model or not level:
            continue
        selected = first('model_identity') or canonical_model(model, overlay, first('started_at') or '')
        # A backend drift trains the model that actually ran. Dynamic selectors
        # and unconfirmed relays retain their separate route evidence.
        actual = first("actual_model")
        dynamic = (first('dynamic_model') or lane.get('dynamic_model') or dynamic_selector(model)
                   or dynamic_selector(first('selector')) or dynamic_selector(lane.get('selector')))
        unconfirmed = first('provider_identity_unconfirmed') or lane.get('provider_identity_unconfirmed')
        unmatched = False
        if not dynamic and not unconfirmed:
            model = selected
            if actual and first('identity_source') == 'provider':
                reported = first('actual_model_identity') or canonical_model(actual, overlay, first('started_at') or '')
                # Unknown native labels are provenance, not invented model cards.
                # A pinned resolved identity or exact registered release wins.
                unmatched = reported == actual and not registered_model(actual, overlay)
                if not unmatched:
                    model = reported
        cell = (model, level)
        family = first("family") or FAMILY_BY_ROLE.get(first("role"))
        if family in FAMILIES and proofs:
            verdicts = {_mechanical_outcome(r) for r in proofs}
            if len(verdicts) == 1:  # Conflicting duplicate proofs are unavailable.
                counts = outcomes.setdefault((model, level, family), {"passes": 0, "trials": 0})
                counts["trials"] += 1
                passed = verdicts.pop()
                counts["passes"] += int(passed)
        bucket = telemetry.setdefault(cell, {"provenance": {}, "in": [], "out": [], "latency": [], "completion_latency": [],
                                             "evidence_flags": set(), "own_cost": {}, "sources": {},
                                             "provider_reported_models": set()})
        if family in FAMILIES and proofs and len({_mechanical_outcome(r) for r in proofs}) == 1:
            source = first('evidence_source') or 'runs.jsonl'
            date = first('started_at')
            key = (source, date, first('evidence_path'), first('date_basis'))
            provenance = bucket['provenance'].setdefault(family, {})
            item = provenance.setdefault(key, {'source': source, 'date': date,
                'path': first('evidence_path'), 'date_basis': first('date_basis'), 'n': 0, 'passes': 0})
            item['n'] += 1
            item['passes'] += int(_mechanical_outcome(proofs[0]))
        if actual:
            bucket['provider_reported_models'].add(actual)
        if unmatched:
            bucket['evidence_flags'].add('model_identity_unconfirmed')
        for record in proofs:
            flags = record.get("evidence_flags")
            if isinstance(flags, list):
                bucket["evidence_flags"].update(flag for flag in flags if isinstance(flag, str) and flag in {
                    "coverage_incomplete", "calibration_unmeasured", "model_identity_unconfirmed",
                    "synthetic_coding_only", "model_harness_specific"})
        pool = first("pool") or first("quota_pool") or lane.get("quota_pool")
        harness = first("harness") or lane.get("harness")
        if pool:
            # Wrapper and dispatch can share one task. Pick at most one measured
            # value per field, not a selector estimate or an empty proof row.
            recorded = [r["own_cost"] for r in ordered if isinstance(r.get("own_cost"), dict)]
            recorded = [cost[pool] if isinstance(cost.get(pool), dict) else cost for cost in recorded]
            costs = bucket["own_cost"].setdefault(pool, {"percent_per_task": [], "requests_per_task": []})
            for field in costs:
                value = next((v for cost in recorded if (v := _number(cost.get(field))) is not None
                              and (v > 0 if field == "requests_per_task" else v >= 0)), None)
                if value is not None:
                    costs[field].append(value)
        # One priced worker telemetry row per task, no identity/proof duplicates.
        token_record = next((r for r in group if isinstance(r.get("tokens"), dict) and r["tokens"]), None)
        if token_record:
            for target, fields in (("in", ("input", "in", "input_tokens")), ("out", ("output", "out", "output_tokens"))):
                value = next((_number(token_record["tokens"][k]) for k in fields if k in token_record["tokens"]), None)
                if value is not None:
                    bucket[target].append(value)
        first_answer = next((value for r in ordered if (value := _first_number(r, "ttfa_s", "time_to_first_answer_s")) is not None), None)
        if first_answer is not None:
            bucket["latency"].append(first_answer)
        completion = next((value for r in ordered if (value := _first_number(r, "completion_time_s")) is not None), None)
        if completion is not None and completion >= 0:
            bucket["completion_latency"].append(completion)
        if pool and (harness or first('evidence_source') == 'bench.fit'):
            source_key = pool + '/' + harness if harness else pool
            source = bucket['sources'].setdefault(source_key, {'ttfa_s': [], 'completion_time_s': []})
            for metric, value in [('ttfa_s', first_answer), ('completion_time_s', completion)]:
                if value is not None:
                    source[metric].append(value)
    return outcomes, telemetry


def configured_benchmark_rows(overlay, read_on):
    """Read exact outside priors that the free feed omits; never construct local run evidence."""
    configured = overlay.get("benchmark_priors") or {}
    for model, levels in configured.items():
        variants = [dict(value, effort=effort) for effort, value in levels.items()]
        catalog = {"artificial_analysis": {model: {"variants": variants}}}
        for effort, raw in levels.items():
            sources, matches, ambiguous = _source_rows(model, effort, catalog, ASSUMPTIONS, read_on, overlay)
            if ambiguous or not matches:
                continue
            sources = [dict(source, url=raw.get("url")) for source in sources]
            quality = {}
            for family in FAMILIES:
                applicable = [source for source in sources if family in source["families"]]
                if applicable:
                    best = max(applicable, key=lambda source: source["weight"])
                    quality[family] = {"mean": best["prior_mean"], "sd": .20, "n_sources": 1,
                                       "sources": [best], "unknown": False, "basis": "external_transfer"}
            row = {"model_key": model, "model_identity": model, "level": effort, "q": quality,
                   "sources": sources, "price_1m": raw.get("pricing"), "read_on": raw.get("read_on"),
                   "flags": ["external_scores_are_heuristic_priors"]}
            yield (model, effort), row


def _source_rows(model, level, catalog, assumptions, read_on, overlay):
    raw = []
    for key, aa in (catalog.get("artificial_analysis") or {}).items():
        if canonical_model(key, overlay) == model:
            entry = (aa.get("levels") or {}).get(level)
            raw.extend(aa.get("variants") or (_variants(entry) if entry else _variants(aa)))
    snapshot = served_snapshot(overlay, model)
    go_model = (catalog.get("go_models") or {}).get(model, {})
    if (not snapshot and model == "deepseek-v4.1-flash" and go_model.get("name") == "DeepSeek V4.1 Flash 1017"
            and go_model.get("release_date") == "2026-10-17"):
        snapshot = "1017"
    variants = current_aa_variants([v for v in raw if v.get("effort", level) == level], overlay, model, snapshot=snapshot)
    ambiguous = len(variants) > 1
    rows = []
    if not ambiguous and variants:
        row = variants[0]
        rows.append(("artificial_analysis", {**row, **{k: v for k, v in (row.get("evaluations") or {}).items()
                                                     if v is not None}}, row))
    live_tb = None
    if not snapshot:
        ac = (catalog.get("aicharts") or {}).get(model) or {}
        tb = ac.get("terminal_bench") if isinstance(ac, dict) else None
        if isinstance(tb, dict) and tb.get("effort") == level and _number(tb.get("accuracy")) is not None:
            live_tb = (_number(tb["accuracy"]), _number(tb.get("ci95")), tb.get("agent"),
                       ac.get("updated_at") or catalog.get("fetched_at") or TB4_DATE,
                       tb.get("source_url") or "https://aicharts.io/api/releases")
    published = (SNAPSHOT_TERMINAL_BENCH_4.get((model, str(snapshot), level)) if snapshot
                 else TERMINAL_BENCH_4.get((model, level)))
    arena = catalog.get("lmarena") or {}
    arena_rows = arena if isinstance(arena, list) else arena.get("rows", [])
    for row in arena_rows:
        if canonical_model(row.get("model_key") or row.get("model"), overlay) == model and (row.get("level") or row.get("effort")) == level:
            rows.append(("lmarena", row, row))
    sources = []
    for publisher, values, raw in rows:
        for name, rule in assumptions["sources"].items():
            if rule.get("source") != publisher:
                continue
            version = str(raw.get("index_version") or "").lower().removeprefix("v")
            if name == "aa_v5_coding_proxy" and version.split(".")[0] != "5":
                continue
            metric = next((key for key in rule["metrics"] if _number(values.get(key)) is not None), None)
            if not metric:
                continue
            value = _number(values[metric])
            if rule["map"] == "linear":
                prior = value / rule["scale"]
            elif rule["map"] == "fraction_or_percent":
                prior = value if value <= 1 else value / 100
            elif rule["map"] == "logistic":
                prior = 1 / (1 + math.exp(max(-700, min(700, (rule["center"] - value) / rule["scale"]))))
            else:
                continue
            source_date = raw.get("read_on") or catalog.get("fetched_at") or read_on
            now, then = _date(read_on), _date(source_date)
            age = max(0, (now - then).total_seconds() / 86400) if now and then else 0
            freshness = 2 ** (-age / assumptions["aggregation"]["freshness_half_life_days"])
            sources.append({"source": publisher, "metric": metric, "value": value,
                            "weight": rule["weight"] * freshness, "read_on": source_date,
                            "prior_mean": max(0.0, min(1.0, prior)), "mapping": name,
                            "families": rule["families"], "assumption": rule["assumption"],
                            "heuristic": True, "id": raw.get("id"), "release_date": raw.get("release_date"),
                            "index_version": raw.get("index_version")})
    # The public AA model page covers efforts the free API and official table omit.
    page_cell = None if snapshot or ambiguous else AA_CLAUDE_55.get(model, {}).get(level)
    if (live_tb or published or page_cell) and not any(s["mapping"] == "aa_terminal" for s in sources):
        if live_tb:
            value, error, harness, tb_date, tb_url = live_tb
        elif published:
            value, error, harness = published
            tb_date, tb_url = TB4_DATE, TB4_URL
        else:
            value, error, harness = page_cell[0], None, "Artificial Analysis"
            tb_date, tb_url = TB4_DATE, AA_MODEL_PAGES + model
        rule = assumptions["sources"]["aa_terminal"]
        now_dt, then_dt = _date(read_on), _date(tb_date)
        age = max(0, (now_dt - then_dt).total_seconds() / 86400) if now_dt and then_dt else 0
        sources.append({"source": "terminal_bench" if (live_tb or published) else "artificial_analysis",
                        "mapping": "aa_terminal", "metric": "terminal_bench_4",
                        "value": value, "score_error_percent": error, "harness": harness,
                        "url": tb_url,
                        "read_on": tb_date, "prior_mean": value / 100, "served_snapshot": snapshot,
                        "assumption": rule["assumption"], "families": rule["families"], "heuristic": True,
                        "weight": rule["weight"] * 2 ** (-age / assumptions["aggregation"]["freshness_half_life_days"])})
    return sources, variants, ambiguous


# A prior, not a provider tariff or a measured speed curve. See docs/SELECTOR.md.
EFFORT_OUTPUT = {"none": .35, "minimal": .45, "low": .60, "medium": .80, "high": 1.,
                 "thinking": 1.15, "xhigh": 1.50, "max": 2.30, "ultra": 3.50}


def _effort_estimates(rows, overlay, catalog, defaults):
    """Compare efforts on the same task without overwriting observations or cash inputs."""
    models = {}
    for row in rows:
        if row["level"] in EFFORT_OUTPUT:
            models.setdefault(row["model_key"], []).append(row)
    published = (overlay.get("policy") or {}).get("evidence", {}).get("effort_output_tokens", {})
    base_in, base_out = defaults["tokens_in"], defaults["tokens_out"]
    for model, levels in models.items():
        if len(levels) < 2:
            continue
        feed = published.get(model, {})
        snapshot = served_snapshot(overlay, model)
        go_model = (catalog.get("go_models") or {}).get(model, {})
        if model == "deepseek-v4.1-flash" and go_model.get("name") == "DeepSeek V4.1 Flash 1017":
            snapshot = snapshot or "1017"
        counts = feed.get("output_tokens_per_task", {}) if feed.get("snapshot") == snapshot else {}
        reported = {r["level"]: n for r in levels if "ambiguous_variants" not in r["flags"]
                    and (n := _number(counts.get(r["level"]))) is not None and n > 0}
        # One standard prompt size. Local outputs from a radically different
        # prompt size (or missing/zero counters) do not calibrate this estimate.
        local = {r["level"]: r["tokens_per_task"]["out"] for r in levels
                 if {"tokens_in_measured", "tokens_out_measured"} <= set(r["flags"])
                 and base_in / 2 <= r["tokens_per_task"]["in"] <= base_in * 2
                 and r["tokens_per_task"]["out"] > 0}
        published_scale = (base_out / reported["high"] if "high" in reported else
                           statistics.median(base_out * EFFORT_OUTPUT[k] / n for k, n in reported.items())
                           if reported else 1.)
        anchors = {k: (n, "local_tokens") for k, n in local.items()}
        anchors.update({r["level"]: (r["tokens_per_task"]["out"], "aa_claude_output_ratio")
                        for r in levels if "tokens_out_effort_proxy" in r["flags"]})
        anchors.update({k: (n * published_scale, "published_output_ratio") for k, n in reported.items()})
        timed = {r["level"]: r["latency_s"] for r in levels if "latency_estimated" not in r["flags"]}
        tariffs = [r["price_1m"] for r in levels if all(r["price_1m"].get(k) is not None for k in ("in", "out"))]
        # A single reference pair prevents tariff/snapshot differences from
        # masquerading as a decrease in compute. Raw exact prices stay intact.
        tariff = {k: max(p[k] for p in tariffs) for k in ("in", "out")} if tariffs else None
        previous = 0.
        for row in sorted(levels, key=lambda r: EFFORT_OUTPUT[r["level"]]):
            level = row["level"]
            multiple = EFFORT_OUTPUT[level]
            nearest = lambda cells: min(cells, key=lambda k: (abs(math.log(EFFORT_OUTPUT[k] / multiple)), k))
            if level in anchors:
                output, basis = anchors[level]
            elif anchors:
                ref = nearest(anchors)
                output, basis = anchors[ref][0] * multiple / EFFORT_OUTPUT[ref], "ladder_from_" + anchors[ref][1]
            else:
                output, basis = base_out * multiple, "conservative_ladder"
            # Heterogeneous workloads occasionally invert medians. Keep those
            # observations, but budget at least 5% more output for the next tier.
            normalized = output <= previous
            output = max(output, previous * 1.05) if normalized else output
            previous = output
            latency = row["latency_s"]
            if "latency_estimated" in row["flags"]:
                ref = nearest(timed) if timed else None
                latency = (timed[ref] * multiple / EFFORT_OUTPUT[ref] if ref else defaults["latency_s"] * multiple)
            row["effort_estimate"] = {
                "tokens_per_task": {"in": base_in, "out": output}, "price_1m": tariff,
                "units": (base_in + 5 * output) / (base_in + 5 * base_out),
                "latency_s": latency, "latency_basis": "ladder" if "latency_estimated" in row["flags"] else "exact_effort",
                "estimated": True, "basis": basis, "monotonic_adjustment": normalized,
                **({"source": feed.get("source"), "read_on": feed.get("read_on"),
                    "published_output_tokens": reported.get(level)} if "published_output_ratio" in basis else {}),
            }


def _admitted_cells(overlay):
    """Standing roster admission defines the percentile population, not the feed."""
    cells = set()
    cards, lanes = overlay.get("model_cards") or {}, overlay.get("lanes") or []
    for model, effort in (overlay.get("effort") or {}).items():
        card = cards.get(model, {})
        model_lanes = [lane for lane in lanes if lane.get("model_key") == model]
        pools = {lane.get("quota_pool") for lane in model_lanes}
        if card.get("pool"):
            pools.add(card["pool"])
        harnesses = None
        if overlay.get("quota_pools"):
            # Reuse standing fleet admission/retention. No runtime or IO is
            # consulted by this pure evidence builder.
            try:
                import fleetctl
            except ModuleNotFoundError:
                from scripts import fleetctl
            if not pools:
                pools = {p for p in overlay["quota_pools"] if model in fleetctl.choosable_models(overlay, p)}
            allowed = {p for p in pools if fleetctl.pool_switches(overlay, {}, p).get(model, False)}
            harnesses = {lane.get("harness") for lane in model_lanes if lane.get("quota_pool") in allowed
                         and lane.get("access_status") == "verified" and lane.get("admission_status") == "active"
                         and lane.get("roles")}
            for pool in allowed:
                if (fleetctl.pool_is_direct(overlay, pool)
                        and card.get("access_status", "verified") == "verified"
                        and card.get("admission_status", "active") == "active"):
                    harnesses.add(pool)
            if not harnesses:
                continue
        elif card.get("hidden") or card.get("status", "current") != "current" or card.get("superseded_by"):
            continue
        controls = effort.get("levels") or {}
        levels = [v for h, values in controls.items() if harnesses is None or h in harnesses for v in values] if isinstance(controls, dict) else list(controls)
        cells.update((canonical_model(model, overlay), level) for level in levels or [effort.get("default", "provider-default")])
    return cells


def _anchor_priors(sources_by_cell, admitted, assumptions):
    """One ranked anchor per family; missing anchors use a co-observed OLS fit."""
    priors = {}
    for family in FAMILIES:
        rules = [(name, rule) for name, rule in assumptions["sources"].items()
                 if rule.get("anchor") and family in rule.get("families", [])]
        if len(rules) > 1:
            raise ValueError("multiple anchor metrics for " + family)
        if not rules:
            for cell, sources in sources_by_cell.items():
                secondary = next((s for s in sources if family == "visual" and family in s["families"] and s["weight"] > 0), None)
                priors[cell, family] = (secondary, None, None)
            continue
        name, rule = rules[0]
        observed = {cell: next((s for s in sources_by_cell[cell] if s["mapping"] == name and s["weight"] > 0), None)
                    for cell in admitted if cell in sources_by_cell}
        observed = {cell: source for cell, source in observed.items() if source is not None}
        values = [s["prior_mean"] for s in observed.values()]
        ranked = {}
        for cell, source in observed.items():
            x = source["prior_mean"]
            # Mean rank / N, including tied ranks. Population excludes imputed,
            # old, watchlist and catalog-only cells.
            ranked[cell] = (sum(v < x for v in values) + (sum(v == x for v in values) + 1) / 2) / len(values)
        for cell, sources in sources_by_cell.items():
            anchor = next((s for s in sources if s["mapping"] == name and s["weight"] > 0), None)
            if anchor and values:
                x = anchor["prior_mean"]
                percentile = ranked.get(cell, min(1.0, (sum(v < x for v in values) + (sum(v == x for v in values) + 1) / 2) / len(values)))
                priors[cell, family] = ({**anchor, "prior_mean": percentile, "percentile_population": len(values)}, rule["metrics"][0], None)
                continue
            fits = []
            for predictor in sources:
                if (predictor["weight"] <= 0 or predictor["source"] != rule["source"]
                        or predictor["mapping"] == name or family not in predictor["families"]):
                    continue
                pairs = []
                for known, y in ranked.items():
                    x = next((s["prior_mean"] for s in sources_by_cell[known]
                              if s["mapping"] == predictor["mapping"] and s["weight"] > 0
                              and s.get("index_version") == predictor.get("index_version")), None)
                    if x is not None:
                        pairs.append((x, y))
                broad_proxy = predictor["mapping"] == "aa_v5_coding_proxy"
                if len(pairs) < (5 if broad_proxy else 3) or (broad_proxy and family not in CODING_FAMILIES):
                    continue
                xbar, ybar = (statistics.mean(p[i] for p in pairs) for i in (0, 1))
                spread = sum((x - xbar) ** 2 for x, _ in pairs)
                if spread <= 1e-12:
                    continue
                slope = sum((x - xbar) * (y - ybar) for x, y in pairs) / spread
                x = predictor["prior_mean"]
                bounded = False
                if broad_proxy:
                    lo, hi = min(x for x, _ in pairs), max(x for x, _ in pairs)
                    edge = min(hi, max(lo, x))
                    if slope <= 0 or abs(x - edge) > (hi - lo) / 4:
                        continue  # No negative fit, distant guesses or extrapolation.
                    bounded, x = x != edge, edge
                intercept = ybar - slope * xbar
                residual = max(.1, math.sqrt(sum((y - intercept - slope * x) ** 2 for x, y in pairs) / (len(pairs) - 2)))
                estimate = max(0.0, min(1.0, intercept + slope * x))
                fits.append((len(pairs), residual, predictor["mapping"], estimate, predictor, slope, intercept, bounded))
            if fits:
                n, residual, _, estimate, predictor, slope, intercept, bounded = min(
                    fits, key=lambda fit: (fit[2] == "aa_v5_coding_proxy", -fit[0], fit[1], fit[2]))
                fit = {"predictor_metric": predictor["metric"], "predictor_mapping": predictor["mapping"],
                       "n": n, "residual_sd": residual, "slope": slope, "intercept": intercept,
                       "boundary_clamped": bounded}
                imputed = {**predictor, "metric": rule["metrics"][0], "value": None,
                           "mapping": name, "prior_mean": estimate, "weight": min(predictor["weight"], rule["weight"]),
                           "families": rule["families"], "imputed": True, "assumption": rule["assumption"]}
                priors[cell, family] = (imputed, rule["metrics"][0], fit)
            else:
                coding = next((s for s in sources if s["mapping"] == "aa_coding" and s["weight"] > 0
                               and family in s["families"]), None)
                priors[cell, family] = (coding, rule["metrics"][0], None)
    return priors


# BR-EVIDENCE-001
def build_evidence(overlay, catalog, ledger_records, read_on=None):
    """Pure builder: one row per canonical model/level, no IO or live state."""
    read_on = read_on or catalog.get("fetched_at") or dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    assumptions = json.loads(json.dumps(ASSUMPTIONS))
    configured = ((overlay.get("policy") or {}).get("evidence") or {}).get("sources") or {}
    for name, override in configured.items():
        if isinstance(override, dict) and override.get("assumption"):
            assumptions["sources"][name] = {**assumptions["sources"].get(name, {}), **override}
    outcomes, telemetry = _observations(overlay, ledger_records)
    cells = set(telemetry) | {(m, l) for m, l, _ in outcomes}
    for model, effort in (overlay.get("effort") or {}).items():
        levels = effort.get("levels") or {}
        exposed = [v for values in levels.values() for v in values] if isinstance(levels, dict) else list(levels)
        cells.update((canonical_model(model, overlay), level) for level in exposed or [effort.get("default", "provider-default")])
    for model, entry in (catalog.get("artificial_analysis") or {}).items():
        if not model.startswith("watchlist:"):
            cells.update((canonical_model(model, overlay), level) for level in (entry.get("levels") or {}))
    admitted = _admitted_cells(overlay)
    source_data = {cell: _source_rows(*cell, catalog, assumptions, read_on, overlay) for cell in cells}
    priors = _anchor_priors({cell: data[0] for cell, data in source_data.items()}, admitted, assumptions)
    rows = []
    for model, level in sorted(cells):
        sources, variants, ambiguous = source_data[model, level]
        flags, q, own = ["external_scores_are_heuristic_priors"], {}, {}
        strata = {"low": {}, "normal": {}, "high": {}}
        if ambiguous:
            flags.append("ambiguous_variants")
        for family in FAMILIES:
            anchor, anchor_metric, fit = priors[(model, level), family]
            family_sources = [anchor] if anchor else []
            prior_strength = assumptions["aggregation"]["strength_per_source"] * anchor["weight"] if anchor else 0.0
            prior_total = prior_strength * anchor["prior_mean"] if anchor else 0.0
            counts = outcomes.get((model, level, family), {"passes": 0, "trials": 0})
            own[family] = dict(counts)
            if prior_strength:
                alpha, beta = prior_total, prior_strength - prior_total
                # Prevent an extreme synthetic score from becoming a point mass.
                alpha, beta = max(alpha, 1e-6), max(beta, 1e-6)
            else:
                alpha, beta = assumptions["unknown"]["alpha"], assumptions["unknown"]["beta"]
            alpha += counts["passes"]
            beta += counts["trials"] - counts["passes"]
            mean = alpha / (alpha + beta)
            sd = math.sqrt(alpha * beta / ((alpha + beta) ** 2 * (alpha + beta + 1)))
            unknown = not family_sources and counts["trials"] == 0
            if unknown:
                sd = max(sd, assumptions["unknown"]["sd_floor"])
                flags.append("unknown:" + family)
            elif family_sources and not counts["trials"]:
                sd = max(sd, assumptions["aggregation"]["external_sd_floor"])
            if fit:
                sd = math.hypot(sd, fit["residual_sd"])
                flags.extend(["imputed", "imputed:" + family])
            q[family] = {"mean": mean, "sd": sd, "n_sources": int(bool(anchor)),
                         "sources": family_sources, "unknown": unknown,
                         "heuristic": bool(family_sources), "prior_strength": prior_strength,
                         "anchor_metric": anchor_metric, "imputed": fit is not None, "imputation": fit}
            if family in CODING_FAMILIES:
                easy_n = counts["trials"]
                easy_wins = counts["passes"]
                easy = {**q[family], "mean": (1 + easy_wins) / (2 + easy_n), "n_sources": 0,
                        "sd": math.sqrt((1 + easy_wins) * (1 + easy_n - easy_wins) /
                                        ((2 + easy_n) ** 2 * (3 + easy_n))),
                        "sources": [], "unknown": False, "heuristic": False, "prior_strength": 0,
                        "imputed": False, "imputation": None, "basis": "local_fit"}
                if easy_n:
                    strata["low"][family] = easy
                # Historical fit proves easy-fit only, not hard-task success. Review
                # and debug transfer less directly than terminal implementation.
                transfer = {"coding-agent": 1., "review": .55, "debug": .65}[family]
                if fit and fit.get("predictor_mapping") == "aa_v5_coding_proxy":
                    transfer *= .65  # Cross-domain prediction is weaker than a direct result.
                hard = {**q[family], "mean": .5 + transfer * ((anchor["prior_mean"] if anchor else .5) - .5),
                        "sd": max(.2, fit["residual_sd"] if fit else 0) if anchor else math.sqrt(1 / 12),
                        "unknown": not bool(anchor), "basis": "external_transfer" if anchor else "unknown"}
                strata["high"][family] = hard
                strata["normal"][family] = hard if anchor else easy if easy_n else hard
            if family == "reasoning" and anchor:
                # Completion checks without a difficulty label do not establish
                # hard-task fit. Keep them in the general posterior only.
                strata["high"][family] = {**q[family], "mean": anchor["prior_mean"],
                                           "sd": assumptions["aggregation"]["external_sd_floor"],
                                           "basis": "external_transfer"}
        measured = telemetry.get((model, level), {})
        page_cell = (AA_CLAUDE_55.get(model, {}).get(level)
                     if not ambiguous and not served_snapshot(overlay, model) else None)
        tokens, token_estimate = {}, None
        for direction in ("in", "out"):
            values = measured.get(direction) or []
            default = assumptions["estimates"]["tokens_" + direction]
            if direction == "out" and not values and page_cell:
                reference = AA_CLAUDE_55["claude-sonnet-5-5"]["high"][1]
                default *= page_cell[1] / reference
                token_estimate = {"source": AA_MODEL_PAGES + model, "benchmark": "AA Intelligence Index v5",
                                  "output_tokens_per_eval_task": page_cell[1], "read_on": TB4_DATE,
                                  "reference": "claude-sonnet-5-5/high", "reference_output_tokens": reference}
                flags.append("tokens_out_effort_proxy")
            tokens[direction] = statistics.median(values) if values else default
            flags.append("tokens_" + direction + ("_measured" if values else "_estimated"))
        price = {"in": None, "out": None}
        for direction, field in (("in", "price_1m_input"), ("out", "price_1m_output")):
            pricing_field = "price_1m_input_tokens" if direction == "in" else "price_1m_output_tokens"
            values = [_number(v.get(field, (v.get("pricing") or {}).get(pricing_field))) for v in variants]
            values = [v for v in values if v is not None]
            if values and len(set(values)) == 1:
                price[direction] = values[0]
            else:
                price[direction] = _number(((catalog.get("go_models") or {}).get(model, {}).get("cost") or {}).get("input" if direction == "in" else "output"))
        flags.append("price_api_equivalent_estimated" if all(v is not None for v in price.values()) else "price_unknown")
        latency = measured.get("latency") or measured.get("completion_latency") or []
        if not measured.get("latency") and measured.get("completion_latency"):
            flags.append("latency_completion_measured")
        flags.extend(measured.get("evidence_flags") or [])
        external_latency = [
            val for v in variants
            if (val := _first_number(v, "ttfa_s", "median_time_to_first_answer_token")
                or _first_number(v.get("performance_v3") or {}, "mean_time_to_first_answer_token_seconds")) is not None
        ]
        flags.append("latency_measured" if latency else "latency_external" if external_latency else "latency_estimated")
        own_cost = {pool: {**{field: statistics.median(values) for field, values in data.items() if values},
                           "trials": max((len(values) for values in data.values()), default=0)}
                    for pool, data in measured.get("own_cost", {}).items() if any(data.values())}
        effort = (overlay.get("effort") or {}).get(model, {})
        source_telemetry = {}
        for source, metrics in measured.get('sources', {}).items():
            metric = 'ttfa_s' if metrics['ttfa_s'] else 'completion_time_s'
            values = metrics[metric]
            if values:
                source_telemetry[source] = {'latency_s': statistics.median(values), 'trials': len(values), 'metric': metric}
        rows.append({"model_key": model, "model": model, "model_identity": model, "level": level, "q": q, "q_by_stakes": strata,
                     "sources": sources, "own": own, "own_cost": own_cost, "tokens_per_task": tokens,
                     **({"token_estimate": token_estimate} if token_estimate else {}),
                     "own_provenance": {family: list(items.values()) for family, items in measured.get('provenance', {}).items()},
                     "source_telemetry": source_telemetry,
                     "provider_reported_models": sorted(measured.get('provider_reported_models', [])),
                     "price_1m": price, "latency_s": statistics.median(latency or external_latency) if latency or external_latency else assumptions["estimates"]["latency_s"],
                     "read_on": read_on, "recheck": effort.get("recheck") or "New release, changed benchmark, or 30 days since read.",
                     "flags": sorted(set(flags))})
    _effort_estimates(rows, overlay, catalog, assumptions["estimates"])
    return {"schema": "fleet-evidence-levels/v1", "rows": rows, "read_on": read_on,
            "assumptions": assumptions,
            "unavailable": {"artificial_analysis": not bool(catalog.get("artificial_analysis")),
                            "lmarena": not bool((catalog.get("lmarena") or {}).get("rows") if isinstance(catalog.get("lmarena"), dict) else catalog.get("lmarena")),
                            "own": not bool(outcomes)}}


def write_evidence(state_dir, overlay, catalog):
    """Read the host-local ledger, ignore incomplete lines, atomically publish."""
    try:
        from fleetctl import atomic_json
    except ModuleNotFoundError:
        from scripts.fleetctl import atomic_json
    state_dir = Path(state_dir)
    try:
        from fleetctl import ledger_lock
    except ModuleNotFoundError:
        from scripts.fleetctl import ledger_lock
    with ledger_lock(state_dir):
        return _write_evidence_locked(state_dir, overlay, catalog, atomic_json)


def _write_evidence_locked(state_dir, overlay, catalog, atomic_json):
    ledger = state_dir / "runs.jsonl"
    records = []
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    result = build_evidence(overlay, catalog, records)
    atomic_json(state_dir / "evidence" / "levels.json", result, allow_nan=False)
    return result
