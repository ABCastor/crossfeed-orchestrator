"""Estimated Pro allowance from answers and API-observed extension wakes."""
from __future__ import annotations

import datetime as dt
import functools
import json
import math
from pathlib import Path
import re
import threading

WEEK = 7 * 86400
_LEDGER_LOCK = threading.Lock()


def is_pro(lane):
    return lane.get("harness") == "chatgpt-chat" and (
        lane.get("worker_level") == "pro" or bool(re.fullmatch(r"chatgpt:[^:]+-pro", str(lane.get("selector") or ""))))


def _rows(path):
    try:
        with path.open(errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
                except ValueError:
                    continue
    except FileNotFoundError:
        return


def _stamp(value):
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.timestamp() if parsed.tzinfo else None
        except ValueError:
            return None
    if type(value) in (int, float) and math.isfinite(value):
        return value / 1000 if value > 100_000_000_000 else value
    return None


def wake_stamp(receipt):
    """Only the extension's timestamped Pro picker observation identifies a wake."""
    if (not isinstance(receipt, dict) or receipt.get("source") != "extension"
            or type(receipt.get("level")) is not int or receipt["level"] != 4):
        return None
    return _stamp(receipt.get("observed_at"))


@functools.lru_cache(maxsize=4)
def _pro_ledger(path, revision):
    """Project only fields needed by the meter; never retain prompts or full rows."""
    result = []
    for row in _rows(path):
        if row.get("harness") != "chatgpt-chat":
            continue
        selector = row.get("selector")
        if not isinstance(selector, str):
            continue
        stamp = _stamp(row.get("ended_at") or row.get("started_at"))
        wake = wake_stamp(row.get("picker_receipt"))
        run_id = row.get("idempotency_key") or row.get("run_id") or stamp
        result.append((selector, row.get("quota_pool"), stamp, wake, row.get("returncode"), run_id))
    return tuple(result)


def _ledger_projection(state_dir):
    path = (Path(state_dir) / "runs.jsonl").resolve()
    with _LEDGER_LOCK:
        try:
            info = path.stat()
        except FileNotFoundError:
            return ()
        # The next call sees any concurrent append, replacement or edit. Clock
        # rolloff is computed below on every use, not cached with the projection.
        revision = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        return _pro_ledger(path, revision)


@functools.lru_cache(maxsize=4)
def _answer_times(path, revision):
    """(selector, ended, seconds) for each answered Crossfeed Chat run; nothing else of the row is kept."""
    result = []
    for row in _rows(path):
        if row.get("harness") != "chatgpt-chat" or row.get("returncode") != 0 or not isinstance(row.get("selector"), str):
            continue
        started, ended = _stamp(row.get("started_at")), _stamp(row.get("ended_at"))
        if started is not None and ended is not None and ended >= started:
            result.append((row["selector"], ended, ended - started))
    return tuple(result)


LATENCY_DAYS = 14
LATENCY_MIN_RUNS = 3


def median_latency(state_dir, selector, *, now=None):
    """Median seconds a saved worker took to answer over the last 14 days, or None below three answers."""
    path = (Path(state_dir) / "runs.jsonl").resolve()
    with _LEDGER_LOCK:
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        rows = _answer_times(path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    clock = (now or dt.datetime.now(dt.timezone.utc)).timestamp()
    times = sorted(seconds for name, ended, seconds in rows
                   if name == selector and clock - LATENCY_DAYS * 86400 < ended <= clock)
    if len(times) < LATENCY_MIN_RUNS:
        return None
    middle = len(times) // 2
    return times[middle] if len(times) % 2 else (times[middle - 1] + times[middle]) / 2


def usage(roster, state_dir, pool, *, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    clock = now.timestamp()
    allowance = roster.get("quota_pools", {}).get(pool, {}).get("pro_weekly_allowance", 0)
    if type(allowance) is not int or allowance < 0:
        raise ValueError("pro_weekly_allowance must be a nonnegative integer")
    lanes = [lane for lane in roster.get("lanes", []) if is_pro(lane) and lane.get("quota_pool") == pool]
    selectors = {lane["selector"] for lane in lanes}
    requests, wakes, timestamps, seen, seen_wakes = 0, 0, [], set(), set()
    for selector, quota_pool, stamp, woke_at, returncode, run_id in _ledger_projection(state_dir):
        if selector not in selectors or quota_pool not in (None, pool):
            continue
        wake_id = (selector, woke_at)
        if (woke_at is not None and clock - WEEK < woke_at <= clock
                and wake_id not in seen_wakes):
            seen_wakes.add(wake_id)
            wakes += 1
            timestamps.append(woke_at)
        if returncode != 0 or stamp is None:
            continue
        identity = (selector, run_id)
        if identity in seen:
            continue
        seen.add(identity)
        if clock - WEEK < stamp <= clock:
            requests += 1
            timestamps.append(stamp)
    total = requests + wakes
    resets = dt.datetime.fromtimestamp(min(timestamps) + WEEK, dt.timezone.utc).isoformat() if timestamps else None
    return {"requests": requests, "wakes": wakes, "used": total, "allowance": allowance,
            "remaining": max(0, allowance - total) if allowance else None, "estimate": True,
            "spent": bool(allowance) and total >= allowance, "next_rolloff_at": resets}


def refresh(roster, state_dir, *, now=None):
    pools = {lane["quota_pool"] for lane in roster.get("lanes", []) if is_pro(lane)}
    meters = {}
    for pool in pools:
        try:
            meters[pool] = usage(roster, state_dir, pool, now=now)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            # An optional Chat transport must not disable the rest of the fleet.
            # Unknown local allowance state cannot admit more Pro work either.
            meters[pool] = {"estimate": True, "unavailable": True, "spent": False}
    roster["chatgpt_pro_usage"] = meters


def blocked(roster, runtime, lane, *, now=None):
    if not is_pro(lane):
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    pool = lane["quota_pool"]
    try:
        from fleetctl import model_blocked
    except ImportError:
        from scripts.fleetctl import model_blocked
    if model_blocked(roster, runtime, pool, lane["model_key"]):
        return "Pro switched off by owner"
    if roster.get("chatgpt_pro_usage", {}).get(pool, {}).get("unavailable"):
        return "Pro estimate unavailable; allowance configuration or local state unreadable"
    block = runtime.get("chatgpt_pro_blocks", {}).get(pool, {})
    until = _stamp(block.get("until"))
    if until and until > now.timestamp():
        return "Pro downgrade or rate limit reported; paused until " + block["until"]
    status = lane.get("gateway_status", {})
    if status.get("quota_blocked") or status.get("rate_limited"):
        return "Pro paused by Crossfeed Chat"
    # In guide mode, a spent weekly estimate only warns. ChatGPT's downgrade or rate-limit
    # report above remains a hard stop.
    guide = roster.get("quota_pools", {}).get(pool, {}).get("pro_allowance_mode") == "guide"
    if roster.get("chatgpt_pro_usage", {}).get(pool, {}).get("spent") and not guide:
        return "Pro rolling 7-day allowance estimate spent"
    return None


def replacements(roster, runtime, lane):
    """Same account's current Extra High, then High. Respect every model switch."""
    try:
        from fleetctl import model_blocked
    except ImportError:
        from scripts.fleetctl import model_blocked
    current = {str(row).casefold() for row in (roster.get("chatgpt_gateway") or {}).get("current_rows") or ["Latest"]}
    found = []
    for level in ("xhigh", "high"):
        for item in roster.get("lanes", []):
            if (item.get("harness") == "chatgpt-chat" and item.get("quota_pool") == lane["quota_pool"]
                    and item.get("worker_level") == level
                    and str(item.get("worker_row", "Latest")).casefold() in current
                    and item.get("access_status") == "verified" and item.get("admission_status") == "active"
                    and not item.get("gateway_status", {}).get("quota_blocked")
                    and not item.get("gateway_status", {}).get("rate_limited")
                    and not model_blocked(roster, runtime, item["quota_pool"], item["model_key"])):
                found.append(item)
    return found


def fallback(lane, reason):
    return {"requested_model": lane["model_key"], "reason": reason,
            "order": ["xhigh", "high"]}


def reset_at(message, value=None, *, now=None):
    """Use an explicit timestamp or unambiguous relative reset, otherwise 24 h."""
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = _stamp(value)
    if stamp is None:
        match = re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})", message or "")
        stamp = _stamp(match[0]) if match else None
    if stamp is None:
        match = re.search(r"(?:reset|retry|try again|available again|paused)[^\n.]{0,40}?\b(?:in|for)\s+(\d+)\s*(minutes?|hours?|days?)", message or "", re.I)
        if match:
            stamp = now.timestamp() + int(match[1]) * {"m": 60, "h": 3600, "d": 86400}[match[2][0].lower()]
    if stamp is None or stamp <= now.timestamp():
        stamp = now.timestamp() + 86400
    return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat().replace("+00:00", "Z")


RATE_LIMIT = re.compile(r"rate[ -]?limit|quota_blocked|rate_limited|(?:you(?:'ve| have)|pro)[^\n]{0,50}(?:reached|exceeded|exhausted)[^\n]{0,30}(?:limit|quota|allowance)", re.I)
LIMIT_REPORT = re.compile(
    r"(?:you(?:['’]ve| have)|i(?:['’]ve| have))\s+(?:reached|exceeded|hit)[^\n.]{0,60}(?:limit|quota|allowance)"
    r"|^(?:ChatGPT\s+)?rate[ -]?limit(?:ed|\s+(?:reached|exceeded))"
    r"|\b(?:I|this chat)\b[^\n.]{0,40}(?:switched|downgraded)[^\n.]{0,50}(?:Thinking|Medium)",
    re.I | re.M)


def mark_spent(state_dir, lane, *, until=None):
    try:
        from fleetctl import locked_runtime
    except ImportError:
        from scripts.fleetctl import locked_runtime
    until = reset_at("", until)
    with locked_runtime(Path(state_dir)) as runtime:
        blocks = runtime.setdefault("chatgpt_pro_blocks", {})
        old = blocks.get(lane["quota_pool"], {}).get("until")
        blocks[lane["quota_pool"]] = {"until": max(old or until, until), "source": "pro-worker-downgrade"}


def text(meter):
    if meter.get("unavailable"):
        return "Pro estimate unavailable; check allowance configuration and local usage ledger"
    if not meter.get("allowance"):
        return "Pro allowance unknown; configure your plan allowance to estimate remaining usage"
    return (f"Pro estimate: {meter['used']}/{meter['allowance']} in rolling 7 days "
            f"({meter['requests']} answered requests + {meter['wakes']} observed wakes); "
            f"{meter['remaining']} estimated remaining")
