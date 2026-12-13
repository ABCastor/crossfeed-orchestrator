"""Split a shared account's quota bar into this machine's use vs other devices / shared members.

Providers report only the combined account percentage (no per-person breakdown). This module compares
hour-aligned quota jumps in `usage-history.jsonl` against ALL local hourly usage logs on this Mac
(native CLI/desktop logs merged with Pi local observations):

- A quota jump during a UTC hour with zero local tokens across all runners on this Mac (and without
  small <=1% spillover from the immediately preceding active hour) belongs to "Other / shared"
  (family members, other computers, phone or web).
- An active hour on this Mac stays attributed to "This Mac" unless a large jump (>= 5%) clearly
  exceeds calibrated local USD spend by >= 3x with exact USD recorded (preventing false blame when
  the operator switches between cheaper and dearer models like Astra vs Sol or Opus vs Sonnet).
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
CAL_MIN_DELTA = 0.75
IDLE_BOUNDARY_SPILLOVER = 1.5
MIXED_MIN_DELTA = 3.0
SOLO_MIXED_MAX_FRACTION = 0.25
SHARED_MIXED_MIN_DELTA = 0.75
SHARED_MIXED_MAX_FRACTION = 0.65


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


def _hourly_map(usage_cost: dict[str, Any] | None) -> dict[int, tuple[int, float, bool]]:
    """Map UTC epoch-hour -> (tokens, usd, usd_exact)."""
    out: dict[int, tuple[int, float, bool]] = {}
    if not isinstance(usage_cost, dict):
        return out
    for row in usage_cost.get("hourly") or ():
        if isinstance(row, list) and len(row) >= 3:
            try:
                hour, tok, usd = int(row[0]), int(row[1]), float(row[2])
            except (TypeError, ValueError):
                continue
            exact = bool(row[3]) if len(row) >= 4 else (usd > 0)
            out[hour] = (max(0, tok), max(0.0, usd), exact)
    return out


def merge_local_hourly(
    pool: str,
    usage_cost: dict[str, Any] | None,
    pi_hourly: dict[int, tuple[int, float, bool]] | None,
    *,
    overlap_claude: bool = True,
) -> dict[str, Any] | None:
    """Combine native CLI/desktop hourly buckets with local Pi activity for one pool.

    Claude's Pi bridge can symlink into `~/.claude/projects`, so when `overlap_claude` is True
    we take the per-hour max instead of summing; disjoint runners (Codex CLI + Pi OpenAI) sum cleanly.
    """
    if not pi_hourly:
        return usage_cost
    native = _hourly_map(usage_cost)
    if not native and not isinstance(usage_cost, dict):
        base: dict[str, Any] = {}
    else:
        base = dict(usage_cost or {})
    merged: list[list[Any]] = []
    overlaps = pool == "claude" and overlap_claude
    for hr in sorted(set(native) | set(pi_hourly)):
        ntok, nusd, nexact = native.get(hr, (0, 0.0, False))
        p_entry = pi_hourly.get(hr)
        if p_entry is None:
            merged.append([hr, ntok, round(nusd, 6), nexact])
            continue
        ptok, pusd, pexact = int(p_entry[0]), float(p_entry[1]), bool(p_entry[2])
        if overlaps:
            if ptok > ntok:
                merged.append([hr, ptok, round(max(nusd, pusd), 6), bool(nexact and pexact)])
            else:
                merged.append([hr, ntok, round(nusd, 6), nexact])
        else:
            tok = ntok + ptok
            usd = nusd + pusd
            # Exact USD holds only when every active contributor in that hour had exact USD.
            exact = ((ntok == 0 or nexact) and (ptok == 0 or pexact) and usd > 0)
            merged.append([hr, tok, round(usd, 6), exact])
    base["hourly"] = merged
    return base


def _hour_deltas(points: list[list[float]]) -> dict[int, float]:
    """Aggregate positive quota deltas into UTC epoch-hour buckets matching local hourly logs."""
    by_hour: dict[int, float] = {}
    for i in range(1, len(points)):
        t0, u0 = points[i - 1]
        t1, u1 = points[i]
        du = u1 - u0
        if du <= 0 or t1 <= t0 or (t1 - t0) > MAX_SPAN_S:
            continue
        h0, h1 = int(t0 // 3600), int(t1 // 3600)
        if h0 == h1:
            by_hour[h1] = by_hour.get(h1, 0.0) + du
        else:
            span = t1 - t0
            for h in range(h0, h1 + 1):
                ov = max(0.0, min(t1, (h + 1) * 3600.0) - max(t0, h * 3600.0))
                if ov > 0:
                    by_hour[h] = by_hour.get(h, 0.0) + du * (ov / span)
    return by_hour


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction)))
    return ordered[idx]


def _calibrate(
    hour_deltas: dict[int, float],
    hourly: dict[int, tuple[int, float, bool]],
) -> tuple[float | None, float | None, int, int]:
    """75th-percentile (tokens_per_pct, usd_per_pct, tok_n, usd_n) from local-active hours.

    Using p75 recovers the true solo burn rate even on a shared account, because shared hours
    have lower local_tokens/delta ratios (local / (du_local + du_other) < R_true).
    """
    tok_ratios: list[float] = []
    usd_ratios: list[float] = []
    for h, du in hour_deltas.items():
        if du < CAL_MIN_DELTA:
            continue
        entry = hourly.get(h)
        if not entry or entry[0] <= 0:
            continue
        tok_ratios.append(entry[0] / du)
        if entry[1] > 0 and entry[2]:
            usd_ratios.append(entry[1] / du)
    ref_tok = _percentile(tok_ratios, 0.75) if len(tok_ratios) >= MIN_CALIBRATION_POINTS else None
    ref_usd = _percentile(usd_ratios, 0.75) if len(usd_ratios) >= MIN_CALIBRATION_POINTS else None
    return ref_tok, ref_usd, len(tok_ratios), len(usd_ratios)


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
    local_tokens = sum(tok for h, (tok, _, _) in hourly.items() if (h + 1) * 3600 > win_start and h * 3600 <= now)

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

    # 2. Hour-aligned delta attribution from usage-history.jsonl + merged local hourly buckets.
    points = sorted(
        [[float(p[0]), float(p[1])] for p in (history_points or ()) if isinstance(p, (list, tuple)) and len(p) >= 2],
        key=lambda p: p[0],
    )
    all_hd = _hour_deltas(points)
    win_h0 = int(win_start // 3600)
    win_points = [p for p in points if p[0] >= win_start - 300]
    win_hd = {h: du for h, du in all_hd.items() if h >= win_h0}

    # Prefer current-window active hours for calibration so a mid-month plan upgrade (e.g. 1x -> 20x)
    # never mixes old tier ratios into the active window. Fall back to full history when too few samples exist.
    ref_tok, ref_usd, tok_cal_n, usd_cal_n = _calibrate(win_hd, hourly)
    if tok_cal_n < MIN_MIXED_CALIBRATION_POINTS:
        all_tok, all_usd, all_tok_n, all_usd_n = _calibrate(all_hd, hourly)
        if ref_tok is None or all_tok_n > tok_cal_n:
            ref_tok, tok_cal_n = all_tok, all_tok_n
        if ref_usd is None or all_usd_n > usd_cal_n:
            ref_usd, usd_cal_n = all_usd, all_usd_n

    local_delta = 0.0
    other_delta = 0.0

    # Handle usage already present before the first recorded point of this window.
    if win_points:
        first_t, first_u = win_points[0]
        if first_u > 0:
            first_h = int(first_t // 3600)
            pre_tok = sum(hourly.get(h, (0, 0.0, False))[0] for h in range(win_h0, first_h + 1))
            if pre_tok == 0:
                other_delta += first_u
            else:
                local_delta += first_u

    for h, du in sorted(win_hd.items()):
        tok, usd, exact = hourly.get(h, (0, 0.0, False))
        prev_tok = hourly.get(h - 1, (0, 0.0, False))[0]
        if tok == 0 and (du >= IDLE_BOUNDARY_SPILLOVER or prev_tok == 0):
            other_delta += du
        elif tok == 0 and prev_tok > 0:
            local_delta += du  # <= 1% tick right after an active hour
        elif shared and du >= SHARED_MIXED_MIN_DELTA:
            est_local: float | None = None
            if exact and usd > 0 and ref_usd and ref_usd > 0 and usd_cal_n >= MIN_MIXED_CALIBRATION_POINTS:
                est_local = usd / ref_usd
            elif ref_tok and ref_tok > 0 and tok_cal_n >= MIN_MIXED_CALIBRATION_POINTS:
                est_local = tok / ref_tok
            if est_local is not None and est_local < du * SHARED_MIXED_MAX_FRACTION:
                local_delta += est_local
                other_delta += du - est_local
            else:
                local_delta += du
        elif (
            not shared
            and du >= MIXED_MIN_DELTA
            and exact
            and usd_cal_n >= MIN_MIXED_CALIBRATION_POINTS
            and ref_usd
            and ref_usd > 0
            and usd > 0
        ):
            est_local = usd / ref_usd
            if est_local < du * SOLO_MIXED_MAX_FRACTION:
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

    tok_rate = ref_tok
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
