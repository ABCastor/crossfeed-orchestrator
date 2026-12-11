"""Split a shared account's quota bar into this machine's use vs other devices / shared members.

Providers report only the combined account percentage (no per-person breakdown). This module compares
consecutive quota jumps in `usage-history.jsonl` against local hourly usage logs on this Mac:

- A quota jump during an interval with zero local tokens on this Mac belongs to "Other / shared"
  (family members, other computers, phone or web).
- When this Mac was also active, a calibrated median USD-per-percent from prior solo intervals splits
  any large excess jump cleanly between "This Mac" and "Other / shared".
- When a peer optionally drops an exact token export in `<state>/peer-usage/<pool>.json`, that exact
  token ratio supersedes the delta estimate.

Pure functions over already-loaded state (plus one optional local JSON read for peer exports); no
network calls, no secrets, no guesswork attribution to named individuals without explicit config.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path
from typing import Any

PEER_DIR = "peer-usage"
PEER_MAX_AGE_S = 24 * 3600
MAX_SPAN_S = 6 * 3600
MIN_CALIBRATION_POINTS = 2
MIN_MIXED_CALIBRATION_POINTS = 3
MIXED_EXCESS_RATIO = 1.35


def _epoch(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)).timestamp()
    return None


def is_shared_plan(plan: Any) -> bool:
    if not isinstance(plan, dict):
        return False
    if plan.get("family") or plan.get("other_payer"):
        return True
    share = plan.get("operator_share_percent")
    return isinstance(share, (int, float)) and not isinstance(share, bool) and share < 100


def other_label(plan: Any) -> str:
    if isinstance(plan, dict):
        other = plan.get("other_payer")
        if isinstance(other, str) and other.strip():
            return f"{other.strip()} / other"
        if plan.get("family"):
            return "Other / family"
    return "Other / shared"


def load_peer_usage(state_dir: Path | None, pool: str, now: float) -> dict[str, Any] | None:
    """Optional host-local peer token export: `<state>/peer-usage/<pool>.json`."""
    if not state_dir or not pool:
        return None
    path = state_dir / PEER_DIR / f"{pool}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    observed = _epoch(raw.get("observed_at"))
    if observed is None or abs(now - observed) > PEER_MAX_AGE_S:
        return None
    return raw


def _hourly_map(usage_cost: dict[str, Any] | None) -> dict[int, tuple[int, float]]:
    out: dict[int, tuple[int, float]] = {}
    if not isinstance(usage_cost, dict):
        return out
    for row in usage_cost.get("hourly") or ():
        if isinstance(row, list) and len(row) == 3:
            try:
                hour, tok, usd = int(row[0]), int(row[1]), float(row[2])
            except (TypeError, ValueError):
                continue
            out[hour] = (max(0, tok), max(0.0, usd))
    return out


def _span_usage(hourly: dict[int, tuple[int, float]], t0: float, t1: float) -> tuple[int, float]:
    h0 = int(t0 // 3600)
    h1 = int(t1 // 3600)
    tok = 0
    usd = 0.0
    for h in range(h0, h1 + 1):
        entry = hourly.get(h)
        if entry:
            tok += entry[0]
            usd += entry[1]
    return tok, usd


def _calibrate(points: list[list[float]], hourly: dict[int, tuple[int, float]]) -> tuple[float | None, float | None, int]:
    """Median (tokens_per_pct, usd_per_pct, sample_count) from local-active quota jumps."""
    tok_ratios: list[float] = []
    usd_ratios: list[float] = []
    for i in range(1, len(points)):
        t0, u0 = points[i - 1]
        t1, u1 = points[i]
        du = u1 - u0
        if du <= 0 or t1 <= t0 or (t1 - t0) > MAX_SPAN_S:
            continue
        span_tok, span_usd = _span_usage(hourly, t0, t1)
        if span_tok > 0:
            tok_ratios.append(span_tok / du)
            if span_usd > 0:
                usd_ratios.append(span_usd / du)
    med_tok = statistics.median(tok_ratios) if len(tok_ratios) >= MIN_CALIBRATION_POINTS else None
    med_usd = statistics.median(usd_ratios) if len(usd_ratios) >= MIN_CALIBRATION_POINTS else None
    return med_tok, med_usd, len(tok_ratios)


def attribute(
    *,
    used_percent: float,
    window_minutes: float | None,
    reset_at: Any,
    history_points: list[list[float]] | None,
    usage_cost: dict[str, Any] | None,
    now: float,
    shared: bool = False,
    label: str = "Other / shared",
    peer_report: dict[str, Any] | None = None,
    window_name: str | None = None,
) -> dict[str, Any] | None:
    """Estimate (local_percent, other_percent, local_tokens, other_tokens_est) for one active window."""
    if not isinstance(usage_cost, dict) or not isinstance(usage_cost.get("hourly"), list):
        return None
    used = max(0.0, min(100.0, float(used_percent)))
    minutes = float(window_minutes) if isinstance(window_minutes, (int, float)) and window_minutes > 0 else None
    reset_epoch = _epoch(reset_at)
    if reset_epoch and minutes:
        win_start = reset_epoch - minutes * 60.0
    elif minutes:
        win_start = now - minutes * 60.0
    else:
        win_start = now - 7 * 86400.0

    hourly = _hourly_map(usage_cost)
    local_tokens = sum(tok for h, (tok, _) in hourly.items() if (h + 1) * 3600 > win_start and h * 3600 <= now)
    local_usd = sum(usd for h, (_, usd) in hourly.items() if (h + 1) * 3600 > win_start and h * 3600 <= now)

    # 1. Exact peer report (optional host-local export from a family member / teammate).
    if isinstance(peer_report, dict):
        peer_windows = peer_report.get("windows") if isinstance(peer_report.get("windows"), dict) else {}
        win_entry = peer_windows.get(window_name) if window_name and isinstance(peer_windows.get(window_name), dict) else peer_report
        peer_tokens = win_entry.get("tokens")
        if isinstance(peer_tokens, (int, float)) and not isinstance(peer_tokens, bool) and peer_tokens >= 0:
            peer_tok = int(peer_tokens)
            total_tok = local_tokens + peer_tok
            if used <= 0:
                local_pct, other_pct = 0.0, 0.0
            elif total_tok > 0:
                local_pct = round(used * local_tokens / total_tok, 1)
                other_pct = round(max(0.0, used - local_pct), 1)
            else:
                local_pct, other_pct = round(used, 1), 0.0
            peer_label = peer_report.get("label") if isinstance(peer_report.get("label"), str) and peer_report.get("label").strip() else label
            if not shared and other_pct < 1.0:
                return None
            return {
                "local_percent": local_pct,
                "other_percent": other_pct,
                "local_tokens": int(local_tokens),
                "other_tokens": peer_tok,
                "other_tokens_est": peer_tok,
                "other_label": peer_label,
                "basis": "peer_reported",
                "shared": bool(shared or other_pct >= 1.0),
            }

    # 2. Delta attribution from usage-history.jsonl + local hourly buckets.
    points = sorted(
        [[float(p[0]), float(p[1])] for p in (history_points or ()) if isinstance(p, (list, tuple)) and len(p) >= 2],
        key=lambda p: p[0],
    )
    med_tok_per_pct, med_usd_per_pct, cal_n = _calibrate(points, hourly)
    win_points = [p for p in points if p[0] >= win_start - 300]
    local_delta = 0.0
    other_delta = 0.0

    if win_points:
        # Handle usage that happened before the first recorded point of this window.
        first_t, first_u = win_points[0]
        if first_u > 0:
            pre_tok, _ = _span_usage(hourly, win_start, first_t)
            if pre_tok == 0:
                other_delta += first_u
            else:
                local_delta += first_u
        for i in range(1, len(win_points)):
            t0, u0 = win_points[i - 1]
            t1, u1 = win_points[i]
            du = u1 - u0
            if du <= 0:
                continue  # flat or reset
            span_tok, span_usd = _span_usage(hourly, t0, t1)
            if span_tok == 0:
                other_delta += du
            elif cal_n >= MIN_MIXED_CALIBRATION_POINTS and med_usd_per_pct and med_usd_per_pct > 0 and span_usd > 0:
                est_local = span_usd / med_usd_per_pct
                if du > est_local * MIXED_EXCESS_RATIO:
                    local_delta += est_local
                    other_delta += du - est_local
                else:
                    local_delta += du
            else:
                local_delta += du

    if used <= 0:
        local_pct, other_pct = 0.0, 0.0
    elif local_delta + other_delta > 0:
        local_pct = round(used * local_delta / (local_delta + other_delta), 1)
        other_pct = round(max(0.0, used - local_pct), 1)
    elif local_tokens == 0:
        local_pct, other_pct = 0.0, round(used, 1)
    else:
        local_pct, other_pct = round(used, 1), 0.0

    if not shared and other_pct < 1.0:
        return None

    tok_rate = med_tok_per_pct
    if tok_rate is None and local_pct >= 1.0 and local_tokens > 0:
        tok_rate = local_tokens / local_pct
    other_tokens_est = int(round(other_pct * tok_rate)) if other_pct > 0 and tok_rate else None

    return {
        "local_percent": local_pct,
        "other_percent": other_pct,
        "local_tokens": int(local_tokens),
        "other_tokens_est": other_tokens_est,
        "other_label": label,
        "basis": "quota_deltas",
        "shared": bool(shared or other_pct >= 1.0),
    }


def format_tokens(value: int | float | None) -> str:
    if value is None or isinstance(value, bool):
        return ""
    v = float(value)
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if v >= size:
            return f"{v / size:.1f}{unit}".replace(".0", "")
    return f"{v:.0f}"


def summary_line(attr: dict[str, Any] | None) -> str | None:
    """Compact one-line legend when another device/member consumed at least 1% of the window."""
    if not isinstance(attr, dict):
        return None
    other_pct = attr.get("other_percent")
    local_pct = attr.get("local_percent")
    if not isinstance(other_pct, (int, float)) or other_pct < 1.0 or not isinstance(local_pct, (int, float)):
        return None
    loc_tok = format_tokens(attr.get("local_tokens"))
    oth_tok = format_tokens(attr.get("other_tokens_est"))
    exact = attr.get("basis") == "peer_reported"
    loc_part = f"This Mac {round(local_pct)}%" + (f" ({loc_tok})" if loc_tok else "")
    oth_label = str(attr.get("other_label") or "Other / shared")
    oth_tok_part = f" ({'' if exact else '~'}{oth_tok}{'' if exact else ' est.'})" if oth_tok else ""
    oth_part = f"{oth_label} {round(other_pct)}%{oth_tok_part}"
    return f"{loc_part} · {oth_part}"
