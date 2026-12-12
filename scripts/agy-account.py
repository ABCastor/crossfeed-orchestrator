#!/usr/bin/env python3
"""Manage additional Antigravity accounts monitored in Crossfeed via isolated official `agy login` homes."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

DEFAULT_OVERLAY = Path.home() / ".config/orchestrator/access-overlay.json"
DEFAULT_STATE = Path.home() / ".local/state/orchestrator"


def account_slug(email: str) -> str:
    local = email.split("@", 1)[0].strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", local).strip("-")
    return slug or "account"


def agy_home(state_dir: Path, slug: str) -> Path:
    root = state_dir / "agy-homes"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    home = root / slug
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def signed_in_account(binary: str, home: Path, timeout: float = 12.0) -> str | None:
    env = {**os.environ, "HOME": str(home)}
    try:
        proc = subprocess.run([binary, "login", "--status"], capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        m = re.match(r"^Signed in as ([^\s]+) \(Google OAuth\)\.$", line.strip())
        if m:
            return m.group(1)
    return None


def pool_entries(email: str, slug: str, label: str, binary: str, gauge_script: Path, home: Path) -> dict[str, dict]:
    cmd = [
        "python3",
        str(gauge_script),
        "--binary",
        binary,
        "--account",
        email,
        "--home",
        str(home),
    ]
    sub = f"antigravity-{slug}"
    plan = {
        "name": f"Antigravity ({label})",
        "billing": "subscription",
        "price": 0,
        "currency": "EUR",
        "allowance": f"Secondary Antigravity account ({email}) monitored via isolated CLI home.",
    }
    return {
        f"antigravity-{slug}-gemini": {
            "label": f"Antigravity ({label}) · Gemini",
            "short_label": f"AGY · {label}",
            "subscription": sub,
            "role": f"Secondary Antigravity Gemini quota gauge ({label}).",
            "plan": plan,
            "quota_source": "Official agy login --status and agy usage --json in isolated HOME.",
            "quota_refresh": {
                "oracle": "command",
                "command": cmd,
                "windows": [
                    "antigravity-quota-summary-gemini-5h",
                    "antigravity-quota-summary-gemini-weekly",
                ],
                "ttl_s": 300,
                "timeout_s": 15,
            },
        },
        f"antigravity-{slug}-3p": {
            "label": f"Antigravity ({label}) · Claude and GPT",
            "short_label": f"AGY · {label}",
            "subscription": sub,
            "role": f"Secondary Antigravity third-party quota gauge ({label}).",
            "plan": plan,
            "quota_source": "Official agy login --status and agy usage --json in isolated HOME.",
            "quota_refresh": {
                "oracle": "command",
                "command": cmd,
                "windows": [
                    "antigravity-quota-summary-3p-5h",
                    "antigravity-quota-summary-3p-weekly",
                ],
                "ttl_s": 300,
                "timeout_s": 15,
            },
        },
    }


def add_to_overlay(overlay_path: Path, entries: dict[str, dict]) -> list[str]:
    data = json.loads(overlay_path.read_text(encoding="utf-8"))
    pools = data.setdefault("quota_pools", {})
    added = []
    for key, cfg in entries.items():
        pools[key] = cfg
        added.append(key)
    tmp = overlay_path.with_name(f".{overlay_path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, overlay_path)
    return added


def cmd_list(args: argparse.Namespace) -> int:
    overlay = json.loads(args.overlay.expanduser().read_text(encoding="utf-8"))
    binary = args.binary or shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    seen: dict[str, tuple[str, Path]] = {}
    for pool_id, cfg in sorted((overlay.get("quota_pools") or {}).items()):
        if not pool_id.startswith("antigravity"):
            continue
        qr = cfg.get("quota_refresh") or {}
        cmd = qr.get("command") or []
        acct = cmd[cmd.index("--account") + 1] if "--account" in cmd and cmd.index("--account") + 1 < len(cmd) else None
        home = Path(cmd[cmd.index("--home") + 1]).expanduser() if "--home" in cmd and cmd.index("--home") + 1 < len(cmd) else Path.home()
        if acct:
            seen.setdefault(acct, (pool_id, home))
    for acct, (pool_id, home) in seen.items():
        live = signed_in_account(binary, home)
        status = "signed in" if live == acct else (f"signed in as {live}" if live else "not signed in")
        print(f"{acct}  home={home}  status={status}  pool={pool_id}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    email = args.email.strip()
    slug = args.slug or account_slug(email)
    label = args.label or email.split("@", 1)[0]
    binary = args.binary or shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    gauge_script = Path(__file__).resolve().with_name("agy-plan-gauge.py")
    home = agy_home(args.state_dir.expanduser(), slug)
    live = signed_in_account(binary, home)
    if live != email:
        if args.register_only:
            print(f"Prepared isolated home {home} (not yet signed in as {email}).")
        else:
            login_cmd = [binary, "login"] + (["--no-browser"] if args.no_browser else [])
            rc = subprocess.run(login_cmd, env={**os.environ, "HOME": str(home)}).returncode
            if rc != 0:
                print(f"agy login exited with code {rc}", file=sys.stderr)
                return rc
            live = signed_in_account(binary, home)
            if live != email:
                print(f"Expected {email}, but home {home} is signed in as {live!r}.", file=sys.stderr)
                return 1
    entries = pool_entries(email, slug, label, binary, gauge_script, home)
    added = add_to_overlay(args.overlay.expanduser(), entries)
    print(f"Registered {', '.join(added)} in {args.overlay.expanduser()} (home: {home}).")
    if live != email:
        print(f"Sign in once with: HOME={home} {binary} login")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overlay", type=Path, default=DEFAULT_OVERLAY)
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--binary", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p_add = sub.add_parser("add")
    p_add.add_argument("email")
    p_add.add_argument("--slug", default=None)
    p_add.add_argument("--label", default=None)
    p_add.add_argument("--no-browser", action="store_true")
    p_add.add_argument("--register-only", action="store_true",
                       help="Create isolated home and add overlay pools without launching interactive login")
    args = parser.parse_args()
    return cmd_list(args) if args.cmd == "list" else cmd_add(args)


if __name__ == "__main__":
    raise SystemExit(main())
