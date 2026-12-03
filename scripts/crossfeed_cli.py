#!/usr/bin/env python3
"""The `crossfeed` command: setup, the menu bar app, and every fleetctl command.

    crossfeed setup      install a stable copy, the agent skill and the `crossfeed` command,
                         then write your overlay (init) and check it (doctor)
    crossfeed menubar    install the macOS menu bar app or the Linux tray from the latest release
    crossfeed console    open the local console (any fleetctl command works the same way)
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

if sys.version_info < (3, 9):
    sys.exit("crossfeed needs Python 3.9 or newer; this is " + platform.python_version())

ROOT = Path(__file__).resolve().parents[1]
REPO = "ABCastor/crossfeed-orchestrator"
REPO_URL = f"https://github.com/{REPO}"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
SKILL_NAME = "crossfeed-orchestrator"
SHIM_MARK = "# crossfeed command, written by `crossfeed setup`"
# What the skill folder needs beside SKILL.md, as (name in the skill folder, path in the install).
SKILL_LINKS = [("SKILL.md", "skill/SKILL.md"), ("references", "skill/references"),
               ("readers", "skill/readers"), ("scripts", "scripts"), ("docs", "docs"),
               ("examples", "examples"), ("BUSINESS-RULES.md", "BUSINESS-RULES.md")]
# Never copied into an install: runtime output and caches a checkout may hold.
SKIP_NAMES = {"__pycache__", "runs", ".sabotage-mirror", ".sabotage-work", "model-cards.json", ".DS_Store",
              "node_modules", ".git"}


def version() -> str:
    try:
        return json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "0.0.0-checkout"


def _home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or _home() / ".local" / "share") / "crossfeed"


def bin_dir() -> Path:
    return Path(os.environ.get("CROSSFEED_BIN_DIR") or _home() / ".local" / "bin")


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or _home() / ".local" / "state") / "crossfeed"


def overlay_path() -> Path:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or _home() / ".config")
    return Path(os.environ.get("ACCESS_OVERLAY") or config / "orchestrator" / "access-overlay.json")


def say(line: str = "") -> None:
    print(line, flush=True)


# ---- setup -----------------------------------------------------------------------------------------

def _package_files() -> list[str]:
    try:
        return json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return ["npm/", "scripts/", "skill/", "docs/", "examples/", "menubar/install-macos.sh",
                "BUSINESS-RULES.md", "NOTICE"]


def package_paths() -> list[str]:
    """The package's own file list (package.json `files`), so an install holds what npm ships."""
    return [entry.rstrip("/") for entry in _package_files() if not entry.startswith("!")] + [
        "package.json", "README.md", "LICENSE"]


def _ignore(directory: str, names: list[str]) -> set[str]:
    """Skip what npm leaves out: the `files` exclusions plus runtime output a checkout may hold."""
    patterns = [entry[1:].rstrip("/") for entry in _package_files() if entry.startswith("!")]
    base = Path(directory).resolve()
    skipped = set()
    for name in names:
        try:
            relative = (base / name).relative_to(ROOT).as_posix()
        except ValueError:
            relative = name
        if name in SKIP_NAMES or name.endswith(".pyc") or any(
                fnmatch.fnmatch(relative, pattern) or
                (pattern.startswith("**/") and fnmatch.fnmatch(name, pattern[3:])) for pattern in patterns):
            skipped.add(name)
    return skipped


def install_copy(link: bool = False) -> Path:
    """Copy (or, from a checkout, link) this package to <data>/versions/<version>; point `current` at it."""
    data = data_dir()
    versions = data / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    target = versions / version()
    if link:
        if target.is_symlink() or not target.exists():
            if target.is_symlink():
                target.unlink()
            target.symlink_to(ROOT, target_is_directory=True)
    elif target.resolve() != ROOT:
        staging = Path(tempfile.mkdtemp(prefix=f".{version()}.", dir=versions))
        for relative in package_paths():
            source = ROOT / relative
            if not source.exists():
                continue
            dest = staging / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, dest, ignore=_ignore, symlinks=True)
            else:
                shutil.copy2(source, dest)
        old = None
        if target.is_symlink():
            target.unlink()
        elif target.exists():
            # The same version installed earlier, by this command: swap, then drop the old copy.
            old = versions / f".{version()}.replaced-{os.getpid()}"
            target.rename(old)
        staging.rename(target)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    current = data / "current"
    fresh = data / f".current-{os.getpid()}"
    if fresh.is_symlink() or fresh.exists():
        fresh.unlink()
    fresh.symlink_to(Path("versions") / version(), target_is_directory=True)
    os.replace(fresh, current)
    return current


def write_shim(current: Path, python: str) -> tuple[Path, str]:
    shim = bin_dir() / "crossfeed"
    body = (f"#!/bin/sh\n{SHIM_MARK}. Runs the copy in {current}.\n"
            f'py="${{CROSSFEED_PYTHON:-{python}}}"\n'
            'command -v "$py" >/dev/null 2>&1 || py=python3\n'
            f'exec "$py" "{current}/scripts/crossfeed_cli.py" "$@"\n')
    if shim.exists() or shim.is_symlink():
        try:
            mine = SHIM_MARK in shim.read_text(encoding="utf-8", errors="replace")
        except OSError:
            mine = False
        if not mine:
            return shim, "kept"
    shim.parent.mkdir(parents=True, exist_ok=True)
    tmp = shim.with_name(f".crossfeed-{os.getpid()}")
    tmp.write_text(body, encoding="utf-8")
    tmp.chmod(0o755)
    os.replace(tmp, shim)
    return shim, "written"


def skill_targets(which: Callable[[str], str | None] = shutil.which) -> list[tuple[str, Path]]:
    home = _home()
    targets = []
    if which("claude") or (home / ".claude").is_dir():
        targets.append(("Claude Code", home / ".claude" / "skills"))
    if which("codex") or (home / ".codex").is_dir() or (home / ".agents").is_dir():
        targets.append(("Codex and other agents", home / ".agents" / "skills"))
    if which("pi") or (home / ".pi").is_dir():
        targets.append(("Pi", Path(os.environ.get("PI_CODING_AGENT_DIR") or home / ".pi" / "agent") / "skills"))
    return targets


def _ours(entry: Path) -> bool:
    if not entry.is_symlink():
        return False
    try:
        return Path(os.readlink(entry)).is_relative_to(data_dir())
    except (OSError, AttributeError):
        return str(os.readlink(entry)).startswith(str(data_dir()))


def link_skill(skills: Path, current: Path, *, force: bool = False) -> tuple[str, list[str]]:
    """Make <skills>/crossfeed-orchestrator a folder of links into the install.

    Only links this command made are replaced. Anything else in the way (a private LIVE-RULES.md
    stays untouched; a real SKILL.md or scripts folder is a conflict) is left alone unless --force,
    which moves it to a dated backup outside every skills folder.
    """
    folder = skills / SKILL_NAME
    if folder.is_symlink():
        return "conflict", [f"{folder} is a link; replace it by hand"]
    folder.mkdir(parents=True, exist_ok=True)
    conflicts = [name for name, _ in SKILL_LINKS
                 if ((folder / name).exists() or (folder / name).is_symlink()) and not _ours(folder / name)]
    moved = []
    if conflicts and not force:
        return "conflict", conflicts
    if conflicts:
        backup = state_dir() / "skill-backups" / f"{dt.datetime.now():%Y%m%d-%H%M%S}" / skills.parent.name
        backup.mkdir(parents=True, exist_ok=True)
        for name in conflicts:
            shutil.move(str(folder / name), str(backup / name))
            moved.append(f"{name} -> {backup / name}")
    for name, relative in SKILL_LINKS:
        entry = folder / name
        if entry.is_symlink():
            entry.unlink()
        entry.symlink_to(current / relative)
    return ("replaced" if moved else "linked"), moved


def _path_has(directory: Path) -> bool:
    return any(Path(part).expanduser() == directory for part in os.environ.get("PATH", "").split(os.pathsep) if part)


def setup(args: argparse.Namespace) -> int:
    python = os.environ.get("CROSSFEED_PYTHON") or sys.executable
    say(f"Crossfeed Orchestrator {version()} setup")
    current = install_copy(link=args.link)
    say(f"  installed   {current} -> {current.resolve()}")
    shim, state = write_shim(current, python)
    if state == "kept":
        say(f"  kept        {shim} (not written by crossfeed setup; left as it is)")
    else:
        say(f"  command     {shim}")
        if not _path_has(shim.parent):
            say(f"              {shim.parent} is not on your PATH. Add this line to your shell profile:")
            say(f'              export PATH="{shim.parent}:$PATH"')
    if args.no_skill:
        say("  skill       skipped (--no-skill)")
    else:
        targets = [("custom", Path(path).expanduser()) for path in args.skills_dir] or skill_targets()
        if not targets:
            say("  skill       no Claude Code, Codex or Pi found; rerun setup after installing one")
        for name, skills in targets:
            result, detail = link_skill(skills, current, force=args.force)
            if result == "conflict":
                say(f"  skill       {name}: {skills / SKILL_NAME} holds files setup did not make: "
                    f"{', '.join(detail)}. Left unchanged; rerun with --force to move them to a backup.")
            else:
                say(f"  skill       {name}: {skills / SKILL_NAME}")
                for line in detail:
                    say(f"              moved {line}")
    fleetctl = [python, str(current / "scripts" / "fleetctl.py")]
    say()
    overlay = overlay_path()
    if overlay.exists():
        say(f"Keeping your overlay at {overlay}. Run `crossfeed init --force` to rewrite it from your CLIs.")
    else:
        init = subprocess.run([*fleetctl, "init"])
        if init.returncode != 0:
            say()
            say("Setup installed Crossfeed, but there is no overlay yet. Sign in to a CLI, then run "
                "`crossfeed init` and `crossfeed doctor`.")
            return 0
    say()
    doctor = subprocess.run([*fleetctl, "doctor"])
    say()
    say("Next: `crossfeed brief` shows each plan's room; `crossfeed console` opens the local console."
        if doctor.returncode == 0 else
        "Next: fix the lines doctor marked, then run `crossfeed doctor` again.")
    return 0


# ---- the menu bar app and the Linux tray -------------------------------------------------------------

def latest_release(timeout: float = 15) -> dict[str, Any] | None:
    url = os.environ.get("CROSSFEED_RELEASES_API") or RELEASES_API
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": f"crossfeed/{version()}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _download(url: str, dest: Path, timeout: float = 120) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": f"crossfeed/{version()}"})
    with urllib.request.urlopen(request, timeout=timeout) as response, dest.open("wb") as handle:
        shutil.copyfileobj(response, handle)


def _asset(release: dict[str, Any], test: Callable[[str], bool]) -> dict[str, Any] | None:
    return next((asset for asset in release.get("assets", []) if test(asset.get("name", "").lower())), None)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _checksum_ok(release: dict[str, Any], name: str, path: Path, work: Path) -> bool:
    sums = _asset(release, lambda asset: asset == "sha256sums")
    if not sums:
        return False
    listing = work / "SHA256SUMS"
    _download(sums["browser_download_url"], listing)
    for line in listing.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower() == _sha256(path)
    return False


def build_instructions(system: str) -> list[str]:
    fleetctl = data_dir() / "current" / "scripts" / "fleetctl.py"
    if system == "Darwin":
        return ["Build it from source (needs the Swift toolchain: `xcode-select --install`):",
                f"  git clone {REPO_URL} ~/crossfeed-orchestrator",
                "  cd ~/crossfeed-orchestrator",
                '  bash menubar/build.sh "$PWD/build"',
                f'  bash menubar/install-macos.sh "$PWD/build/Crossfeed.app" {fleetctl} "$(command -v python3)"',
                "A build from source is signed only for this Mac. See docs/CROSSFEED-TRAY.md."]
    return ["Build it from source (needs Go 1.23 or newer, a D-Bus session and an AppIndicator panel):",
            f"  git clone {REPO_URL} ~/crossfeed-orchestrator",
            "  cd ~/crossfeed-orchestrator",
            '  bash menubar/build.sh "$PWD/build"',
            f'  "$PWD/build/Crossfeed" -fleetctl {fleetctl}',
            "See docs/LINUX.md for autostart and the panel."]


def _install_mac(release: dict[str, Any], work: Path, python: str) -> int:
    asset = _asset(release, lambda name: name.endswith("-macos.zip"))
    if not asset:
        return 2
    archive = work / asset["name"]
    say(f"Downloading {asset['name']} from {release.get('tag_name', 'the latest release')}")
    _download(asset["browser_download_url"], archive)
    unpacked = work / "app"
    subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(unpacked)], check=True)
    app = next(unpacked.glob("*.app"), None)
    if app is None:
        say("The download holds no .app; nothing was installed.")
        return 1
    signed = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)],
                            capture_output=True, text=True)
    gate = subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", "--verbose=2", str(app)],
                          capture_output=True, text=True)
    if signed.returncode != 0 or gate.returncode != 0 or "Notarized Developer ID" not in gate.stderr:
        say("The downloaded app failed its signature check, so it was not installed:")
        say("  " + (signed.stderr.strip() or gate.stderr.strip() or "not notarised"))
        return 1
    say("Signature verified: Developer ID, notarised by Apple.")
    installer = ROOT / "menubar" / "install-macos.sh"
    fleetctl = data_dir() / "current" / "scripts" / "fleetctl.py"
    if not fleetctl.exists():
        fleetctl = ROOT / "scripts" / "fleetctl.py"
    return subprocess.run(["bash", str(installer), str(app), str(fleetctl), python]).returncode


def _install_linux(release: dict[str, Any], work: Path) -> int:
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    name = f"crossfeed-tray-linux-{arch}"
    asset = _asset(release, lambda candidate: candidate == name)
    if not arch or not asset:
        return 2
    binary = work / name
    say(f"Downloading {name} from {release.get('tag_name', 'the latest release')}")
    _download(asset["browser_download_url"], binary)
    if not _checksum_ok(release, name, binary, work):
        say("The download does not match the release's SHA256SUMS, so it was not installed.")
        return 1
    say("Checksum verified against the release's SHA256SUMS.")
    dest = data_dir() / "tray" / "Crossfeed"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, dest)
    dest.chmod(0o755)
    fleetctl = data_dir() / "current" / "scripts" / "fleetctl.py"
    say(f"Installed {dest}. Start it, and add the same line to your desktop's autostart:")
    say(f"  {dest} -fleetctl {fleetctl}")
    return 0


def menubar(args: argparse.Namespace) -> int:
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        say("The menu bar app runs on macOS and the tray on Linux; this system has neither.")
        return 1
    try:
        release = latest_release()
    except (OSError, ValueError) as exc:
        say(f"Could not read the latest release ({exc}).")
        release = None
    with tempfile.TemporaryDirectory(prefix="crossfeed-menubar-") as tmp:
        result = 2
        if release:
            python = os.environ.get("CROSSFEED_PYTHON") or sys.executable
            result = _install_mac(release, Path(tmp), python) if system == "Darwin" else _install_linux(release, Path(tmp))
        if result != 2:
            return result
    say("No release with a " + ("signed macOS app" if system == "Darwin" else "Linux tray build")
        + " is published yet.")
    for line in build_instructions(system):
        say(line)
    return 0


# ---- entry -------------------------------------------------------------------------------------------

HELP = f"""usage: crossfeed <command> [options]

Crossfeed Orchestrator {{version}}: shows how much is left on each AI coding plan you pay for
and sends every agent job to a plan that has room.

  setup      install Crossfeed, its agent skill and this command, then run init and doctor
  init       write your overlay from the coding CLIs installed and signed in here
  doctor     check what this machine can run and what is missing
  brief      each plan's room, reset and price, in one table
  select     choose a plan, model and thinking level for a role (--role implementation --json)
  dispatch   choose and run a worker (see docs/USAGE.md)
  decide     run a typed judgment (requires optional crossfeed-decisions module)
  studio-repo  ask Google AI Studio about a public or explicitly scoped local repository (opt-in, read-only)
  console    open the local console (--no-open prints the link instead)
  remote     serve the owner-only phone dashboard (see docs/REMOTE-CONSOLE.md)
  menubar    install the macOS menu bar app or the Linux tray

Every other fleetctl command works too: crossfeed <command> --help.
Docs: {REPO_URL}
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    os.environ["CROSSFEED_COMMAND"] = "crossfeed"  # messages name `crossfeed`, not fleetctl.py
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP.replace("{version}", version()), end="")
        return 0
    if argv[0] in ("--version", "-V", "version"):
        print(version())
        return 0
    if argv[0] == "decide":
        # BR-DECIDE-001: core has no decision-module dependency.
        try:
            from crossfeed_decisions.cli import main as decision_main
        except ModuleNotFoundError as exc:
            if exc.name != "crossfeed_decisions":
                raise
            print("Optional decision module not installed. See docs/DECISIONS.md.", file=sys.stderr)
            return 3
        return decision_main(argv[1:])
    if argv[0] == "setup":
        parser = argparse.ArgumentParser(prog="crossfeed setup",
                                         description="Install Crossfeed, its agent skill and the crossfeed command.")
        parser.add_argument("--no-skill", action="store_true", help="do not link the agent skill")
        parser.add_argument("--skills-dir", action="append", default=[],
                            help="link the skill into this skills folder instead of the detected ones")
        parser.add_argument("--force", action="store_true",
                            help="move files in the way of the skill links to a dated backup")
        parser.add_argument("--link", action="store_true",
                            help="link the install to this checkout instead of copying it (for development)")
        return setup(parser.parse_args(argv[1:]))
    if argv[0] == "menubar":
        parser = argparse.ArgumentParser(prog="crossfeed menubar",
                                         description="Install the menu bar app (macOS) or the tray (Linux).")
        return menubar(parser.parse_args(argv[1:]))
    if argv[0] == "remote":
        script = ROOT / "scripts" / "remote_console.py"
        os.execv(sys.executable, [sys.executable, str(script), *argv[1:]])
    fleetctl = ROOT / "scripts" / "fleetctl.py"
    os.execv(sys.executable, [sys.executable, str(fleetctl), *argv])
    return 0  # not reached


if __name__ == "__main__":
    sys.exit(main())
