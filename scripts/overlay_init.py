"""`fleetctl init`: write a small overlay from the coding CLIs this machine actually has.

Detection looks for each CLI on PATH and for the presence of its own sign-in state (a file the
CLI keeps, or a Keychain item on macOS). It never opens, reads or prints a credential: a file is
checked with stat, a Keychain item without `-w`, an environment variable by name only.

The overlay it writes holds only the plans that are installed and signed in. A CLI that is
installed but signed out is reported with the command that signs it in; run init again with
--force afterwards. OpenCode is written as an unverified candidate: its sign-in can belong to any
provider, so Crossfeed cannot tell whether it is an OpenCode Go plan.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

SOURCE = ("fleetctl init: the levels this CLI accepts. Quality per level is not measured; "
          "replace with your own check when you have one.")
RECHECK = "A new model or CLI release, or 30 days after read_on, whichever comes first."


def _home(env: Mapping[str, str]) -> Path:
    return Path(env.get("HOME") or Path.home())


def _keychain_item(service: str, account: str | None = None) -> bool:
    """True when a macOS Keychain item exists. Without -w, `security` never returns the secret."""
    tool = Path("/usr/bin/security")
    if sys.platform != "darwin" or not tool.is_file():
        return False
    argv = [str(tool), "find-generic-password", "-s", service]
    if account:
        argv += ["-a", account]
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _sign_in_claude(env, keychain):
    home = _home(env)
    if keychain("Claude Code-credentials", None):
        return "macOS Keychain item `Claude Code-credentials`"
    path = home / ".claude" / ".credentials.json"
    if _file(path):
        return f"{_tilde(path, home)} present"
    return None


def _sign_in_codex(env, keychain):
    home = _home(env)
    path = Path(env.get("CODEX_HOME") or home / ".codex") / "auth.json"
    return f"{_tilde(path, home)} present" if _file(path) else None


def _sign_in_agy(env, keychain):
    home = _home(env)
    if keychain("gemini", "antigravity"):
        return "macOS Keychain item `gemini` / `antigravity`"
    path = Path(env.get("GEMINI_CLI_HOME") or home / ".gemini") / "antigravity-cli" / "antigravity-oauth-token"
    return f"{_tilde(path, home)} present" if _file(path) else None


def _sign_in_opencode(env, keychain):
    home = _home(env)
    path = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / "opencode" / "auth.json"
    return f"{_tilde(path, home)} present" if _file(path) else None


def _sign_in_copilot(env, keychain):
    home = _home(env)
    for name in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        if env.get(name):
            return f"${name} is set"
    path = Path(env.get("COPILOT_HOME") or home / ".copilot") / "config.json"
    return f"{_tilde(path, home)} present" if _file(path) else None


def _tilde(path: Path, home: Path) -> str:
    try:
        return "~/" + str(path.relative_to(home))
    except ValueError:
        return str(path)


# One row per supported CLI: its binary, how to sign in, and where its sign-in lives.
CLIS = [
    {"id": "claude", "name": "Claude Code", "binary": "claude", "sign_in": "claude  (then /login)",
     "probe": _sign_in_claude},
    {"id": "codex", "name": "Codex CLI", "binary": "codex", "sign_in": "codex login", "probe": _sign_in_codex},
    {"id": "agy", "name": "Antigravity CLI", "binary": "agy", "sign_in": "agy  (sign in when asked)",
     "probe": _sign_in_agy},
    {"id": "opencode", "name": "OpenCode", "binary": "opencode", "sign_in": "opencode auth login",
     "probe": _sign_in_opencode},
    {"id": "copilot", "name": "GitHub Copilot CLI", "binary": "copilot", "sign_in": "copilot  (then /login)",
     "probe": _sign_in_copilot},
]
# Found and named, but Crossfeed has no adapter for them.
UNSUPPORTED = [{"id": "gemini", "name": "Gemini CLI", "binary": "gemini",
                "why": "no Crossfeed adapter; Gemini models run through the Antigravity CLI (agy)"}]


def detect(env: Mapping[str, str] | None = None, which: Callable[[str], str | None] | None = None,
           keychain: Callable[[str, str | None], bool] | None = None) -> list[dict[str, Any]]:
    env = os.environ if env is None else env
    if which is None:
        def which(binary):
            return shutil.which(binary, path=env.get("PATH"))
    keychain = keychain or _keychain_item
    found = []
    for cli in CLIS:
        path = which(cli["binary"])
        evidence = cli["probe"](env, keychain) if path else None
        found.append({"id": cli["id"], "name": cli["name"], "path": path, "signed_in": bool(evidence),
                      "evidence": evidence, "sign_in": cli["sign_in"], "supported": True})
    for cli in UNSUPPORTED:
        path = which(cli["binary"])
        if path:
            found.append({"id": cli["id"], "name": cli["name"], "path": path, "signed_in": None,
                          "evidence": None, "why": cli["why"], "supported": False})
    return found


def _effort(harness: str, levels: list[str], default: str, today: str, *,
            knee: str | None = None, by_role: dict[str, str] | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"levels": {harness: levels}, "default": default, "knee": knee or default,
                             "by_role": by_role or {}, "recheck": RECHECK,
                             "evidence": {"status": "unmeasured", "source": SOURCE, "read_on": today}}
    return entry


def _lane(lane_id, model_key, harness, provider, selector, pool, roles, *, modes=("read-only", "write"),
          verified=True, notes="Written by fleetctl init.", timeout_s=1500, tier="standard"):
    return {"lane_id": lane_id, "model_key": model_key, "harness": harness, "provider": provider,
            "selector": selector, "access_status": "verified" if verified else "unverified",
            "admission_status": "active" if verified else "candidate", "quality_tier": tier,
            "roles": list(roles), "allowed_modes": list(modes), "quota_pool": pool,
            "capabilities": {"input": ["text"], "output": ["text"], "native_search": False},
            "max_parallel": 1, "max_tasks_per_run": 1, "timeout_s": timeout_s, "retries": 0,
            "notes": notes}


def _plan(name: str, billing: str = "subscription") -> dict[str, Any]:
    return {"name": name, "price": None, "currency": "USD", "billing": billing, "allowance": None}


def build_overlay(found: list[dict[str, Any]], today: str | None = None,
                  which: Callable[[str], str | None] | None = None) -> dict[str, Any]:
    """The overlay for the signed-in CLIs in `found`. Prices and allowances stay unset."""
    today = today or dt.date.today().isoformat()
    which = which or shutil.which
    use = {row["id"] for row in found if row.get("supported") and row["path"] and row["signed_in"]}
    overlay: dict[str, Any] = {
        "schema_version": 3,
        "identity": "access-overlay",
        "updated_at": today,
        "purpose": ("Written by `fleetctl init` from the coding CLIs found on this machine. "
                    "Edit plan names, prices and allowances to match what you pay for."),
        "policy": {"effort_defaults": {}},
        "quota_pools": {}, "model_cards": {}, "lanes": [], "effort": {},
        # Fixed per-role lane lists for `route`; `select` ranks from evidence and needs none.
        "routing": {"roles": {}}, "model_evidence": {},
    }
    pools, cards, lanes, effort = (overlay["quota_pools"], overlay["model_cards"], overlay["lanes"],
                                   overlay["effort"])
    claude_levels = ["low", "medium", "high", "xhigh", "max"]
    codex_levels = ["low", "medium", "high", "xhigh", "max"]
    if "claude" in use:
        pools["claude"] = {"label": "Claude", "funding": "included", "plan": _plan("Claude subscription"),
                           "quota_refresh": {"oracle": "claude", "ttl_s": 1800}}
        for order, (key, name, alias, default) in enumerate([
                ("claude-fable-5-1", "Fable 5.1", "fable", "high"),
                ("claude-opus-5-5", "Opus 5.5", "opus", "high"),
                ("claude-sonnet-5-5", "Sonnet 5.5", "sonnet", "high"),
                ("claude-haiku-5-5", "Haiku 5.5", "haiku", "medium")], start=1):
            cards[key] = {"pool": "claude", "name": name, "status": "current", "order": order,
                          "aliases": [alias], "lineage": "anthropic"}
            effort[key] = _effort("claude", claude_levels, default, today,
                                  by_role={"probe": "low", "review": "high", "audit": "xhigh"})
        overlay["policy"]["effort_defaults"]["claude"] = "claude-opus-5-5"
    if "codex" in use:
        pools["codex"] = {"label": "Codex (ChatGPT)", "funding": "included", "plan": _plan("ChatGPT plan with Codex"),
                          "quota_refresh": {"oracle": "codex", "ttl_s": 1800}}
        for order, (key, name, default, roles) in enumerate([
                ("gpt-6-astra", "GPT-6 Astra", "xhigh", {"review": "xhigh"}),
                ("gpt-6.1-sol", "GPT-6.1 Sol", "medium", {"implementation": "xhigh", "builder": "high",
                                                         "review": "xhigh", "probe": "low"}),
                ("gpt-6-luna", "GPT-6 Luna", "medium", {"probe": "low", "lookup": "low"})], start=1):
            cards[key] = {"pool": "codex", "name": name, "status": "current", "order": order, "lineage": "openai"}
            effort[key] = _effort("codex", codex_levels, default, today, by_role=roles)
        overlay["policy"]["effort_defaults"]["codex"] = "gpt-6.1-sol"
    if "agy" in use:
        # oauth_cli_keychain reads the CLI's own current sign-in (Keychain on macOS, its owner-only
        # file on Linux) for the quota summary only; it never renews or switches the login.
        pools["antigravity-gemini"] = {
            "label": "Antigravity · Gemini", "funding": "included", "plan": _plan("Antigravity"),
            "quota_refresh": {"oracle": "antigravity", "ttl_s": 1800, "oauth_cli_keychain": True,
                              "windows": ["antigravity-quota-summary-gemini-5h",
                                          "antigravity-quota-summary-gemini-weekly"]}}
        pools["antigravity-argon"] = {
            "label": "Antigravity · Argon", "funding": "included", "plan": _plan("Antigravity, Argon allowance"),
            "quota_refresh": {"oracle": "antigravity", "ttl_s": 1800, "oauth_cli_keychain": True,
                              "windows": ["antigravity-quota-summary-argon-weekly"]}}
        # Antigravity has no read-only mode, so its lanes take write work only.
        for level in ("medium", "high"):
            lanes.append(_lane(f"antigravity-gemini-flash-38-{level}", "gemini-3.8-flash", "agy", "antigravity",
                               f"gemini-3.8-flash-{level}", "antigravity-gemini",
                               ["implementation", "debug"], modes=("write",)))
        lanes.append(_lane("antigravity-gemini-4-argon-high", "gemini-4-argon", "agy", "antigravity",
                           "gemini-4-argon-high", "antigravity-argon",
                           ["design", "visual", "frontend-visual", "writing"], modes=("write",), tier="frontier"))
        selector = overlay["policy"].setdefault("selector", {})
        selector["mode_by_role"] = {role: "write" for role in ("design", "visual", "frontend-visual", "writing")}
        selector["families_by_role"] = {"design": "visual", "visual": "visual", "writing": "writing"}
        cards["gemini-3.8-flash"] = {"name": "Gemini 3.8 Flash", "status": "current", "lineage": "google"}
        cards["gemini-4-argon"] = {"name": "Gemini 4 Argon", "status": "current", "lineage": "google"}
        effort["gemini-3.8-flash"] = _effort("agy", ["low", "medium", "high"], "medium", today)
        effort["gemini-4-argon"] = _effort("agy", ["low", "medium", "high"], "high", today)
    if "opencode" in use:
        note = ("Unverified: an OpenCode sign-in can be for any provider. If yours is an OpenCode Go plan, "
                "set access_status to verified and admission_status to active, and add your Go key "
                "(see docs/QUOTA-REFRESH.md).")
        pools["opencode-go"] = {"label": "OpenCode Go", "short_label": "Go", "funding": "included",
                                "plan": _plan("OpenCode Go"),
                                "quota_refresh": {"oracle": "opencode-go", "ttl_s": 600}}
        for key, roles in (("kimi-k2.7-code", ["implementation"]), ("deepseek-v4-flash", ["review", "repo-map"])):
            lanes.append(_lane(f"opencode-go-{key}", key, "opencode", "opencode-go", f"opencode-go/{key}",
                               "opencode-go", roles, verified=False, notes=note, timeout_s=1200))
            effort[key] = _effort("opencode", [], "provider-default", today)
    if "copilot" in use:
        # GitHub's entitlement reader signs in through the GitHub CLI; without gh the pool is unmeasured.
        refresh = {"oracle": "copilot", "ttl_s": 1800} if which("gh") else None
        pools["github-copilot"] = {"label": "GitHub Copilot", "funding": "included", "plan": _plan("GitHub Copilot"),
                                   "model_selection": "auto-only", "quota_refresh": refresh}
        lanes.append(_lane("github-copilot-auto", "github-copilot-auto", "copilot", "github-copilot", "auto",
                           "github-copilot", ["review"], modes=("read-only",), timeout_s=600, tier="observer"))
        effort["github-copilot-auto"] = _effort("copilot", [], "service-chosen", today)
    # `route` reads fixed lane lists per role and band; one list serves every band here.
    routed: dict[str, list[str]] = {}
    for lane in lanes:
        if lane["admission_status"] == "active":
            for role in lane["roles"]:
                routed.setdefault(role, []).append(lane["lane_id"])
    overlay["routing"]["roles"] = {role: {band: list(ids) for band in ("quality_first", "conserve", "critical")}
                                   for role, ids in sorted(routed.items())}
    if not overlay["policy"]["effort_defaults"]:
        del overlay["policy"]["effort_defaults"]
    return overlay


def write_overlay(path: Path, overlay: dict[str, Any], *, force: bool) -> Path | None:
    """Write atomically. An existing overlay is refused without force, and backed up with it."""
    path = path.expanduser()
    backup = None
    if path.exists():
        if not force:
            raise FileExistsError(str(path))
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        n = 1
        while backup.exists():
            backup = path.with_name(f"{path.name}.bak-{stamp}-{n}")
            n += 1
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(overlay, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return backup


def report(found: list[dict[str, Any]]) -> list[str]:
    lines = ["Coding CLIs on this machine:"]
    for row in found:
        if not row.get("supported"):
            lines.append(f"  skip     {row['name']:20s} {row['path']} ({row['why']})")
        elif not row["path"]:
            lines.append(f"  absent   {row['name']:20s} not on PATH")
        elif row["signed_in"]:
            lines.append(f"  ready    {row['name']:20s} {row['path']} (sign-in: {row['evidence']})")
        else:
            lines.append(f"  sign in  {row['name']:20s} {row['path']} (no sign-in found; run: {row['sign_in']})")
    return lines


def init_command(overlay_path: Path, *, force: bool = False, dry_run: bool = False,
                 env: Mapping[str, str] | None = None) -> int:
    # Name the command the person typed: `crossfeed` from npm, fleetctl.py from a clone.
    me = "crossfeed" if (env or os.environ).get("CROSSFEED_COMMAND") else "fleetctl.py"
    found = detect(env)
    for line in report(found):
        print(line)
    overlay = build_overlay(found)
    ready = [row for row in found if row.get("supported") and row["path"] and row["signed_in"]]
    signed_out = [row for row in found if row.get("supported") and row["path"] and not row["signed_in"]]
    print()
    if not ready:
        print("No signed-in coding CLI found, so there is nothing to route to yet.")
        if signed_out:
            print(f"Sign in to one of the CLIs above, then run `{me} init` again.")
        else:
            print("Install and sign in to at least one of: Claude Code, Codex CLI, Antigravity CLI, "
                  f"OpenCode or GitHub Copilot CLI, then run `{me} init` again.")
        return 1
    pools = ", ".join(overlay["quota_pools"])
    if dry_run:
        print(json.dumps(overlay, indent=2, ensure_ascii=False))
        return 0
    try:
        backup = write_overlay(overlay_path, overlay, force=force)
    except FileExistsError:
        print(f"An overlay already exists at {overlay_path}. Nothing was changed.")
        print(f"Run `{me} init --force` to replace it (the current file is kept as a dated backup).")
        return 1
    if backup:
        print(f"Backed up the previous overlay to {backup}")
    print(f"Wrote {overlay_path}: {len(overlay['quota_pools'])} plan(s) ({pools}), "
          f"{len(overlay['effort'])} model(s).")
    if signed_out:
        names = ", ".join(row["name"] for row in signed_out)
        print(f"Left out until signed in: {names}. Sign in, then run `{me} init --force`.")
    print(f"Next: {me} doctor")
    return 0
