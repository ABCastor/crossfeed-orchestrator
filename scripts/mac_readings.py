"""Share one machine's quota readings with another over the tailnet.

The Mac holds every provider sign-in, so it is the single reader. It serves its saved
snapshots (numbers, reset clocks, source names; no keys, no account names) from the phone
view. A second machine (a Linux server) pulls them, keeps a copy with the fetch time, and
adopts a pool's snapshot when it is newer than its own. Its own readers still run for any
pool whose adopted reading has aged past the pool's TTL, so a sleeping Mac degrades to
"stale, and here is how old", never to a blind selection.

Configure the puller with `<state>/readings-source.json` {"url": "https://<mac>.<tailnet>.ts.net:8444/crossfeed/readings.json"}
or $FLEET_READINGS_URL. Without either, nothing here runs.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

try:
    import native_usage, pi_observations, api_usage
except ImportError:  # imported from the console as scripts.mac_readings
    from scripts import native_usage, pi_observations, api_usage

SCHEMA = 1
CONFIG = "readings-source.json"
CACHE = "mac-readings.json"
MAX_BYTES = 1_000_000
FETCH_TIMEOUT_S = 4
MIN_INTERVAL_S = 60  # one attempt a minute at most, so a sleeping Mac never costs every command its timeout
ATTEMPT = "mac-readings.attempt"
GRACE_S = 900  # an adopted reading this young needs no local read: the Mac keeps its own refresh clock
# What a snapshot may carry across. Anything else is dropped at the door, on both sides.
# `resets` (the glance's `limit_resets`) and `tokens` travel with the numbers they belong to: without
# them the other machine's glance showed neither the reset grants nor the token sparkline.
KEYS = ("available", "observed_at", "source", "plan", "windows", "idle_windows", "precision_percentage_points",
        "provider_used_percent", "reset_percent", "reset_inventory_read", "reader_binding", "account_binding", "provider", "credits", "spend_credits", "account_usage", "billing",
        "per_model", "per_model_error", "per_day", "model_quota", "resets", "tokens")
SECRETISH = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|sk-[\w-]{12,}|Bearer\s+\S+|eyJ[\w-]{20,}")


def _clean(snapshot: Any) -> dict[str, Any] | None:
    if not isinstance(snapshot, dict) or snapshot.get("available") is not True:
        return None
    kept = {key: snapshot[key] for key in KEYS if key in snapshot}
    if "tokens" in kept and (block := native_usage._token_block(kept["tokens"])) is None:
        del kept["tokens"]
    elif "tokens" in kept:
        kept["tokens"] = block
    if not isinstance(kept.get("observed_at"), str) or SECRETISH.search(json.dumps(kept)):
        return None
    return kept


def _pool_tokens(state_dir: Path, roster: dict[str, Any] | None, now: dt.datetime | None) -> dict[str, Any]:
    """{pool: {today, days}} from this machine's saved usage-cost caches; a pool with no cache has none."""
    rows = {pool: {"pool": pool} for pool in (roster or {}).get("quota_pools", {})}
    for pool, config in ((roster or {}).get("quota_pools") or {}).items():
        reader = (config or {}).get("quota_refresh") if isinstance(config, dict) else None
        provider = native_usage.cost_provider(reader)
        if not provider or not isinstance(pool, str) or (reader or {}).get("local_usage_cost") is not True:
            continue
        try:
            raw_cost = json.loads((state_dir / f"{provider}-cli-usage-cost.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        cost = native_usage.usage_cost_slice(raw_cost, reader) if isinstance(raw_cost, dict) else None
        if isinstance(cost, dict) and (block := native_usage.token_history(cost, now)):
            rows[pool].update(tokens=block, usage_cost=cost)
    entries = list(rows.values())
    api_usage.attach(entries, state_dir, now=now)
    pi_observations.attach_tokens(entries, state_dir, now or dt.datetime.now(dt.timezone.utc),
                                  native_usage._local_cost_roots("claude"))
    return {row["pool"]: row["tokens"] for row in entries if "tokens" in row}


def export(state_dir: Path, now: dt.datetime | None = None,
           roster: dict[str, Any] | None = None) -> dict[str, Any]:
    """The readings this machine would share: usable snapshots only, allow-listed keys."""
    try:
        runtime = json.loads((state_dir / "runtime.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        runtime = {}
    snapshots = runtime.get("quota_snapshots") if isinstance(runtime, dict) else None
    cleaned = {pool: row for pool, snap in sorted((snapshots or {}).items())
               if isinstance(pool, str) and (row := _clean(snap))}
    tokens = _pool_tokens(state_dir, roster, now)
    for pool, block in tokens.items():
        if pool in cleaned:
            cleaned[pool] = {**cleaned[pool], "tokens": block}
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = {"schema": SCHEMA, "generated_at": stamp, "snapshots": cleaned}
    observed = {p:b for p,b in tokens.items() if b.get("observed")}
    if observed:
        # A Google API key need not have an allowance snapshot. Never invent one.
        result.update(token_day=(now or dt.datetime.now()).astimezone().date().isoformat(), observed_tokens=observed)
    return result


def source_url(state_dir: Path) -> str | None:
    url = os.environ.get("FLEET_READINGS_URL")
    if not url:
        try:
            url = json.loads((state_dir / CONFIG).read_text(encoding="utf-8")).get("url")
        except (OSError, ValueError, AttributeError):
            return None
    # https, or plain http only to this machine itself (an ssh tunnel or a local relay)
    ok = isinstance(url, str) and (url.startswith("https://") or url.startswith(("http://127.0.0.1:", "http://localhost:")))
    return url if ok else None


def _http_get(url: str, timeout: float) -> bytes:
    # The tailnet gateway names the caller; nothing secret is sent.
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "crossfeed-readings"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https only, checked above
        return response.read(MAX_BYTES + 1)


def _last_good(cache: Path) -> dict[str, Any] | None:
    try:
        kept = json.loads(cache.read_text(encoding="utf-8"))
        return kept if isinstance(kept, dict) and isinstance(kept.get("snapshots"), dict) else None
    except (OSError, ValueError):
        return None


def pull(state_dir: Path, *, fetch: Callable[[str, float], bytes] | None = None,
         now: dt.datetime | None = None, min_interval_s: float = MIN_INTERVAL_S) -> dict[str, Any] | None:
    """Fetch the other machine's readings and keep them; on any failure return the last copy."""
    url = source_url(state_dir)
    if not url:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    cache = state_dir / CACHE
    attempt = state_dir / ATTEMPT
    try:
        if min_interval_s > 0 and 0 <= time.time() - attempt.stat().st_mtime < min_interval_s:
            return _last_good(cache)
    except OSError:
        pass
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        attempt.touch()
    except OSError:
        pass
    try:
        body = (fetch or _http_get)(url, FETCH_TIMEOUT_S)
        if len(body) > MAX_BYTES:
            raise ValueError("too large")
        data = json.loads(body)
        if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("snapshots"), dict):
            raise ValueError("unexpected shape")
        snapshots = {pool: row for pool, snap in data["snapshots"].items()
                     if isinstance(pool, str) and (row := _clean(snap))}
        kept = {"fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "snapshots": snapshots}
        state_dir.mkdir(parents=True, exist_ok=True)
        observed = data.get("observed_tokens")
        if isinstance(observed, dict) and isinstance(data.get("token_day"), str):
            day = dt.date.fromisoformat(data["token_day"])
            kept.update(token_day=day.isoformat(), observed_tokens={pool:block for pool,value in observed.items()
                        if pool in pi_observations.POOLS.values() and (block := native_usage._token_block(value))
                        and block.get("observed")})
        temporary = cache.with_suffix(".tmp")
        temporary.write_text(json.dumps(kept, sort_keys=True), encoding="utf-8")
        os.replace(temporary, cache)
        return kept
    except Exception:  # noqa: BLE001 - asleep, offline or odd: serve the last good copy
        return _last_good(cache)


def _parse(stamp: Any) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def adopt(runtime: dict[str, Any], kept: dict[str, Any] | None, pools: set[str] | None = None) -> list[str]:
    """Put the other machine's snapshot in `runtime` for each pool where it is newer than ours.

    The snapshot is marked origin "mac" with the time it was fetched. A failure our own
    reader recorded for that pool is cleared: a good reading from the Mac supersedes it.
    Returns the pools adopted.
    """
    if not kept:
        return []
    snapshots = runtime.setdefault("quota_snapshots", {})
    errors = runtime.setdefault("quota_refresh_errors", {})
    adopted = []
    for pool, row in kept["snapshots"].items():
        if pools is not None and pool not in pools:
            continue
        theirs = _parse(row.get("observed_at"))
        mine = _parse((snapshots.get(pool) or {}).get("observed_at"))
        if theirs is None or (mine is not None and mine >= theirs):
            continue
        snapshots[pool] = {**row, "origin": "mac", "origin_fetched_at": kept.get("fetched_at")}
        errors.pop(pool, None)
        adopted.append(pool)
    return adopted


def attach_shared_tokens(rows, state_dir, now):
    """Use the last Mac presentation reading, independent of the allowance clock."""
    if not state_dir or not (state_dir / CACHE).exists() or not source_url(state_dir):
        return
    kept = _last_good(state_dir / CACHE) or {}
    try:
        age = (now.astimezone().date() - dt.date.fromisoformat(kept["token_day"])).days
    except (ValueError, KeyError, TypeError):
        return
    observed = kept.get("observed_tokens")
    if not isinstance(observed, dict):
        return
    for row in rows:
        if (row.get("api") or {}).get("includes_pi_tokens"):
            continue  # keep the reconciled local API days and their token projection together
        block = native_usage._token_block(observed.get(row["pool"]))
        if block and 0 <= age < 30 and block.get("observed"):
            days = (block["days"] + [0] * age)[-30:]
            row["tokens"] = {**block, "days": days, "today": days[-1]}
        elif age >= 30 and row.get("reading_origin") == "mac" and (row.get("tokens") or {}).get("observed"):
            row.pop("tokens")


def origin_of(snapshot: dict[str, Any]) -> str:
    return "mac" if snapshot.get("origin") == "mac" else "local"
