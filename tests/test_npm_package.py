"""The npm package: what it ships, the launcher's Python check, setup and the menu bar download."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = json.loads((ROOT / "package.json").read_text())
CLI = ROOT / "scripts" / "crossfeed_cli.py"
LAUNCHER = ROOT / "npm" / "crossfeed.js"
NODE = shutil.which("node")
NPM = shutil.which("npm")


def tracked():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
    return set(filter(None, out.decode().split("\0")))


@unittest.skipUnless(NPM, "npm is not installed")
class PackContents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = subprocess.run([NPM, "pack", "--dry-run", "--json", "--ignore-scripts"], cwd=ROOT,
                             capture_output=True, text=True, timeout=300)
        if run.returncode != 0:
            raise AssertionError(run.stderr)
        cls.files = {entry["path"] for entry in json.loads(run.stdout)[0]["files"]}

    def test_ships_only_tracked_files(self):
        self.assertEqual(sorted(self.files - tracked()), [])

    def test_ships_what_setup_and_the_skill_need(self):
        for path in ("npm/crossfeed.js", "scripts/crossfeed_cli.py", "scripts/fleetctl.py",
                     "scripts/overlay_init.py", "scripts/claude-agent.sh", "skill/SKILL.md",
                     "skill/readers/claude-code.md", "docs/USAGE.md", "examples/access-overlay.example.json",
                     "menubar/install-macos.sh", "BUSINESS-RULES.md", "LICENSE", "NOTICE", "README.md",
                     "package.json"):
            self.assertIn(path, self.files)

    def test_leaves_out_tests_journals_caches_and_private_skill_files(self):
        for path in self.files:
            self.assertFalse(path.startswith(("tests/", "bench/", ".github/", "menubar/mac/")), path)
            self.assertNotIn("__pycache__", path)
            self.assertFalse(path.endswith((".pyc", "CHANGES.log", ".png")), path)
        for private in ("skill/LIVE-RULES.md", "skill/references/operator.md"):
            self.assertNotIn(private, self.files)


class PackageJson(unittest.TestCase):
    def test_no_install_scripts_and_a_working_bin(self):
        scripts = PACKAGE.get("scripts", {})
        for hook in ("preinstall", "install", "postinstall", "prepare", "prepack", "postpack"):
            self.assertNotIn(hook, scripts)
        self.assertEqual(PACKAGE["bin"], {"crossfeed": "npm/crossfeed.js"})
        self.assertTrue(LAUNCHER.read_text().startswith("#!/usr/bin/env node\n"))
        self.assertTrue(os.access(LAUNCHER, os.X_OK))
        self.assertEqual(PACKAGE["name"], "@abcastor/crossfeed")

    def test_version_comes_from_package_json(self):
        run = subprocess.run([sys.executable, str(CLI), "--version"], capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), PACKAGE["version"])


@unittest.skipUnless(NODE, "node is not installed")
class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        (self.bin / "node").symlink_to(NODE)

    def launch(self, *args, **env):
        return subprocess.run([str(self.bin / "node"), str(LAUNCHER), *args], capture_output=True, text=True,
                              env={"PATH": str(self.bin), "HOME": str(self.bin), **env}, timeout=60)

    def test_missing_python_is_named_with_a_fix(self):
        run = self.launch("doctor")
        self.assertEqual(run.returncode, 127)
        self.assertIn("crossfeed needs Python 3.9 or newer. No python3 was found on PATH.", run.stderr)

    def test_old_python_is_refused_by_version(self):
        old = self.bin / "python3"
        old.write_text("#!/bin/sh\necho 3.8\n")
        old.chmod(0o755)
        run = self.launch("doctor")
        self.assertEqual(run.returncode, 127)
        self.assertIn("Found: python3 3.8.", run.stderr)

    def test_hands_arguments_and_exit_code_to_python(self):
        run = self.launch("--version", CROSSFEED_PYTHON=sys.executable)
        self.assertEqual((run.returncode, run.stdout.strip()), (0, PACKAGE["version"]), run.stderr)


class Setup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="crossfeed setup ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.bin = Path(tmp.name) / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        for name in ("claude", "codex"):
            tool = self.bin / name
            tool.write_text("#!/bin/sh\necho 0.0.0\n")
            tool.chmod(0o755)
        auth = self.home / ".codex" / "auth.json"
        auth.parent.mkdir()
        auth.write_text('{"synthetic": true}')
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "LANG": "C.UTF-8",
                    "FLEET_NO_AUTO_REFRESH": "1", "PYTHONDONTWRITEBYTECODE": "1"}

    def setup_run(self, *args):
        return subprocess.run([sys.executable, str(CLI), "setup", *args], capture_output=True, text=True,
                              env=self.env, timeout=300)

    def test_installs_a_stable_copy_the_command_and_the_skill(self):
        run = self.setup_run()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        current = self.home / ".local/share/crossfeed/current"
        self.assertTrue((current / "scripts/fleetctl.py").is_file())
        self.assertFalse(current.resolve().is_relative_to(ROOT))
        self.assertFalse(any(current.resolve().rglob("__pycache__")))
        shim = self.home / ".local/bin/crossfeed"
        version = subprocess.run([str(shim), "--version"], capture_output=True, text=True, env=self.env)
        self.assertEqual(version.stdout.strip(), PACKAGE["version"], version.stderr)
        for skills in (".claude/skills", ".agents/skills"):
            skill = self.home / skills / "crossfeed-orchestrator"
            self.assertIn("name: crossfeed-orchestrator", (skill / "SKILL.md").read_text())
            self.assertTrue((skill / "scripts/fleetctl.py").is_file())
            self.assertTrue((skill / "references").is_dir())
        self.assertIn("is not on your PATH", run.stdout)
        overlay = json.loads((self.home / ".config/orchestrator/access-overlay.json").read_text())
        self.assertEqual(set(overlay["quota_pools"]), {"codex"})
        self.assertRegex(run.stdout, r"No (blocking )?problems found\.")
        again = self.setup_run()  # idempotent: the overlay and the skill links are kept
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("Keeping your overlay", again.stdout)

    def test_foreign_skill_files_are_left_alone_until_forced(self):
        skill = self.home / ".claude/skills/crossfeed-orchestrator"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("an older hand install\n")
        (skill / "LIVE-RULES.md").write_text("private rules\n")
        run = self.setup_run()
        self.assertIn("holds files setup did not make: SKILL.md", run.stdout)
        self.assertEqual((skill / "SKILL.md").read_text(), "an older hand install\n")
        run = self.setup_run("--force")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertTrue((skill / "SKILL.md").is_symlink())
        self.assertEqual((skill / "LIVE-RULES.md").read_text(), "private rules\n")
        backups = list((self.home / ".local/state/crossfeed/skill-backups").rglob("SKILL.md"))
        self.assertEqual([path.read_text() for path in backups], ["an older hand install\n"])

    def test_an_unrelated_crossfeed_command_is_not_replaced(self):
        shim = self.home / ".local/bin/crossfeed"
        shim.parent.mkdir(parents=True)
        shim.write_text("#!/bin/sh\necho mine\n")
        run = self.setup_run("--no-skill")
        self.assertIn("not written by crossfeed setup", run.stdout)
        self.assertEqual(shim.read_text(), "#!/bin/sh\necho mine\n")

    def test_nothing_signed_in_still_installs_and_says_what_is_next(self):
        (self.home / ".codex/auth.json").unlink()
        run = self.setup_run("--no-skill")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("there is no overlay yet", run.stdout)
        self.assertTrue((self.home / ".local/bin/crossfeed").exists())


class Releases(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipUnless(platform.system() == "Linux", "the tray download is the Linux path")
class Menubar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "www").mkdir()
        handler = lambda *a, **k: Releases(*a, directory=str(self.root / "www"), **k)  # noqa: E731
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.env = {"HOME": str(self.root / "home"), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                    "CROSSFEED_RELEASES_API": f"{self.base}/latest.json"}

    def run_menubar(self):
        return subprocess.run([sys.executable, str(CLI), "menubar"], capture_output=True, text=True,
                              env=self.env, timeout=60)

    def publish(self, payload: bytes, listed_hash: str):
        arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
        name = f"crossfeed-tray-linux-{arch}"
        (self.root / "www" / name).write_bytes(payload)
        (self.root / "www" / "SHA256SUMS").write_text(f"{listed_hash}  {name}\n")
        assets = [{"name": n, "browser_download_url": f"{self.base}/{n}"} for n in (name, "SHA256SUMS")]
        (self.root / "www" / "latest.json").write_text(json.dumps({"tag_name": "v9.9.9", "assets": assets}))

    def test_no_release_prints_build_steps(self):
        run = self.run_menubar()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("No release with a Linux tray build is published yet.", run.stdout)
        self.assertIn("bash menubar/build.sh", run.stdout)

    def test_verified_download_installs_and_a_bad_checksum_does_not(self):
        payload = b"#!/bin/sh\necho tray\n"
        self.publish(payload, "0" * 64)
        run = self.run_menubar()
        self.assertEqual(run.returncode, 1)
        self.assertIn("does not match", run.stdout)
        tray = self.root / "home/.local/share/crossfeed/tray/Crossfeed"
        self.assertFalse(tray.exists())
        self.publish(payload, hashlib.sha256(payload).hexdigest())
        run = self.run_menubar()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(tray.read_bytes(), payload)
        self.assertIn("-fleetctl", run.stdout)


if __name__ == "__main__":
    unittest.main()
