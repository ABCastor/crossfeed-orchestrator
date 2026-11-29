"""A stranger's first five minutes: init, doctor and select on an empty HOME."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fleetctl  # noqa: E402
import overlay_init  # noqa: E402
import selector  # noqa: E402

FLEETCTL = ROOT / "scripts" / "fleetctl.py"
TODAY = "2026-11-28"


def fake_cli(bindir: Path, name: str) -> Path:
    path = bindir / name
    path.write_text("#!/bin/sh\necho \"$0 0.0.0-test\"\n")
    path.chmod(0o755)
    return path


class FreshHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fresh install ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.bin = Path(tmp.name) / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        self.overlay = self.home / ".config" / "orchestrator" / "access-overlay.json"
        self.state = self.home / ".local" / "state" / "orchestrator"
        # Only the fake CLIs and the basic system tools: nothing from the machine running the tests.
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin",
                    "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}

    def sign_in(self, cli):
        files = {"claude": ".claude/.credentials.json", "codex": ".codex/auth.json",
                 "agy": ".gemini/antigravity-cli/antigravity-oauth-token",
                 "opencode": ".local/share/opencode/auth.json", "copilot": ".copilot/config.json"}
        path = self.home / files[cli]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"synthetic": true}')
        return path

    def cli(self, *args, refresh=False):
        env = dict(self.env, FLEET_NO_AUTO_REFRESH="0" if refresh else "1")
        return subprocess.run([sys.executable, str(FLEETCTL), *args], env=env, text=True,
                              capture_output=True, timeout=120)


class DetectionTests(FreshHome):
    def test_reports_installed_signed_in_signed_out_and_absent(self):
        for name in ("claude", "codex", "agy", "gemini"):
            fake_cli(self.bin, name)
        self.sign_in("codex")
        rows = {row["id"]: row for row in overlay_init.detect(self.env, keychain=lambda *_: False)}
        self.assertTrue(rows["codex"]["signed_in"])
        self.assertIn("~/.codex/auth.json", rows["codex"]["evidence"])
        self.assertFalse(rows["claude"]["signed_in"])
        self.assertEqual(rows["claude"]["sign_in"], "claude  (then /login)")
        self.assertIsNone(rows["opencode"]["path"])
        self.assertFalse(rows["gemini"]["supported"])

    def test_detection_never_opens_the_credential(self):
        fake_cli(self.bin, "codex")
        auth = self.sign_in("codex")
        auth.chmod(0)  # unreadable: a check that read the file would fail here
        self.addCleanup(auth.chmod, 0o600)
        with mock.patch("builtins.open", side_effect=AssertionError("opened a file")), \
                mock.patch.object(Path, "read_text", side_effect=AssertionError("read a file")), \
                mock.patch.object(Path, "read_bytes", side_effect=AssertionError("read a file")):
            rows = {row["id"]: row for row in overlay_init.detect(self.env, keychain=lambda *_: False)}
        self.assertTrue(rows["codex"]["signed_in"])

    def test_keychain_item_counts_as_a_sign_in(self):
        fake_cli(self.bin, "claude")
        seen = []
        rows = {row["id"]: row for row in overlay_init.detect(
            self.env, keychain=lambda service, account: seen.append((service, account)) or True)}
        self.assertTrue(rows["claude"]["signed_in"])
        self.assertIn(("Claude Code-credentials", None), seen)


class InitTests(FreshHome):
    def test_writes_only_signed_in_plans_and_doctor_passes(self):
        for name in ("claude", "codex", "agy", "opencode", "copilot"):
            fake_cli(self.bin, name)
        for name in ("codex", "agy", "opencode", "copilot"):
            self.sign_in(name)
        run = self.cli("init")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("sign in  Claude Code", run.stdout)
        self.assertIn("Left out until signed in: Claude Code", run.stdout)
        overlay = json.loads(self.overlay.read_text())
        self.assertEqual(set(overlay["quota_pools"]),
                         {"codex", "antigravity-gemini", "antigravity-argon", "opencode-go", "github-copilot"})
        self.assertNotIn("claude-opus-5-5", overlay["model_cards"])
        # OpenCode cannot prove which provider plan its sign-in is for.
        self.assertTrue(all(lane["access_status"] == "unverified" for lane in overlay["lanes"]
                            if lane["harness"] == "opencode"))
        self.assertEqual(self.overlay.stat().st_mode & 0o777, 0o600)
        validate = subprocess.run(["bash", str(ROOT / "scripts/roster.sh"), "validate"], text=True,
                                  capture_output=True, env=dict(self.env, ACCESS_OVERLAY=str(self.overlay)))
        self.assertEqual(validate.returncode, 0, validate.stdout + validate.stderr)
        doctor = self.cli("doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertRegex(doctor.stdout, r"No (blocking )?problems found\.")
        self.assertNotIn("to fix", doctor.stdout)
        self.assertIn("skip     opencode-go", doctor.stdout)
        self.assertIn("ok       codex      -> ", doctor.stdout)

    def test_refuses_to_overwrite_and_backs_up_with_force(self):
        fake_cli(self.bin, "codex")
        self.sign_in("codex")
        self.overlay.parent.mkdir(parents=True)
        self.overlay.write_text('{"mine": true}')
        run = self.cli("init")
        self.assertEqual(run.returncode, 1)
        self.assertIn("already exists", run.stdout)
        self.assertEqual(self.overlay.read_text(), '{"mine": true}')
        run = self.cli("init", "--force")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        backups = list(self.overlay.parent.glob("access-overlay.json.bak-*"))
        self.assertEqual([path.read_text() for path in backups], ['{"mine": true}'])
        self.assertIn("codex", json.loads(self.overlay.read_text())["quota_pools"])

    def test_nothing_signed_in_writes_nothing_and_says_what_to_do(self):
        fake_cli(self.bin, "claude")
        run = self.cli("init")
        self.assertEqual(run.returncode, 1)
        self.assertIn("No signed-in coding CLI found", run.stdout)
        self.assertIn("claude  (then /login)", run.stdout)
        self.assertFalse(self.overlay.exists())
        doctor = self.cli("doctor")
        self.assertEqual(doctor.returncode, 1)
        self.assertIn("fleetctl.py init", doctor.stdout)

    def test_dry_run_prints_and_writes_nothing(self):
        fake_cli(self.bin, "codex")
        self.sign_in("codex")
        run = self.cli("init", "--dry-run")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('"quota_pools"', run.stdout)
        self.assertFalse(self.overlay.exists())

    def test_fresh_effort_evidence_is_dated_and_complete(self):
        found = [{"id": cli, "path": f"/bin/{cli}", "signed_in": True, "supported": True}
                 for cli in ("claude", "codex", "agy", "opencode", "copilot")]
        overlay = overlay_init.build_overlay(found, today=TODAY, which=lambda _: None)
        now = fleetctl.parse_iso(f"{TODAY}T12:00:00Z")
        with tempfile.TemporaryDirectory() as state:
            self.assertEqual(fleetctl.effort_problems(overlay, Path(state), now), [])
        self.assertIsNone(overlay["quota_pools"]["github-copilot"]["quota_refresh"])  # no gh, no gauge


class FirstSelectTests(FreshHome):
    def test_implementation_select_survives_a_failed_codex_gauge(self):
        """The README's second command crashed with KeyError 'pressure_percent' on a fresh install."""
        found = [{"id": "codex", "path": "/bin/codex", "signed_in": True, "supported": True}]
        self.overlay.parent.mkdir(parents=True)
        self.overlay.write_text(json.dumps(overlay_init.build_overlay(found, which=lambda _: None)))
        # No codex binary and no sign-in: the gauge read fails, as on a fresh machine.
        run = self.cli("select", "--role", "implementation", "--json", refresh=True)
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        choice = json.loads(run.stdout)["choice"]
        self.assertEqual((choice["pool"], choice["pool_state"]), ("codex", "GAUGE_ERROR"))

    def test_a_used_up_plan_is_skipped_and_the_reason_is_printed(self):
        found = [{"id": cli, "path": f"/bin/{cli}", "signed_in": True, "supported": True}
                 for cli in ("codex", "agy")]
        self.overlay.parent.mkdir(parents=True)
        self.overlay.write_text(json.dumps(overlay_init.build_overlay(found, which=lambda _: None)))
        now = fleetctl.utc_now()
        weekly = {"used_percent": 100, "window_minutes": 10080,
                  "reset_at": fleetctl.iso(now + fleetctl.dt.timedelta(days=2))}
        self.state.mkdir(parents=True)
        fleetctl.atomic_json(self.state / "runtime.json", {"quota_snapshots": {"codex": {
            "source": "codex", "observed_at": fleetctl.iso(now), "windows": {"weekly": weekly}}}})
        run = self.cli("select", "--role", "implementation")
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        self.assertIn("agy-agent.sh", run.stdout.splitlines()[0])
        self.assertIn("skipped codex: pool exhausted or switched off (3 routes)", run.stdout)

    def test_every_pool_price_shape_carries_pressure(self):
        shapes = []
        fleet = mock.Mock(wraps=fleetctl)
        fleet.FleetError = fleetctl.FleetError
        for state, evidence, no_limit in (("GAUGE_ERROR", {"gauge_error": "signed out"}, False),
                                          ("UNKNOWN", {}, True), ("ABUNDANT", {"windows": {}}, False)):
            fleet.pool_has_no_known_limit = mock.Mock(return_value=no_limit)
            fleet.current_pool_state = mock.Mock(return_value=(state, evidence))
            fleet.pool_level = mock.Mock(return_value="normal")
            shapes.append(selector._pool_price({}, {}, "codex", {}, fleet))
        for shape in shapes:
            self.assertIn("pressure_percent", shape, shape)


class DoctorSplitTests(unittest.TestCase):
    def test_old_evidence_is_worth_knowing_but_missing_effort_blocks(self):
        found = [{"id": "codex", "path": "/bin/codex", "signed_in": True, "supported": True}]
        roster = overlay_init.build_overlay(found, today="2026-01-01", which=lambda _: None)
        with tempfile.TemporaryDirectory() as tmp:
            overlay = Path(tmp) / "overlay.json"
            overlay.write_text(json.dumps(roster))
            out = io.StringIO()
            env = {"FLEET_NO_AUTO_REFRESH": "1", "HOME": tmp}
            with mock.patch.dict(os.environ, env), mock.patch.object(fleetctl.shutil, "which", return_value="/bin/x"), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(fleetctl.doctor_command(overlay, Path(tmp)), 0, out.getvalue())
            self.assertIn("note     gpt-6.1-sol: stale effort evidence", out.getvalue())
            self.assertIn("worth knowing", out.getvalue())
            del roster["effort"]["gpt-6.1-sol"]
            overlay.write_text(json.dumps(roster))
            out = io.StringIO()
            with mock.patch.dict(os.environ, env), mock.patch.object(fleetctl.shutil, "which", return_value="/bin/x"), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(fleetctl.doctor_command(overlay, Path(tmp)), 1, out.getvalue())
            self.assertIn("EFFORT   gpt-6.1-sol: missing effort data", out.getvalue())


class ExampleOverlayTests(unittest.TestCase):
    def test_example_is_small_and_valid(self):
        example = json.loads((ROOT / "examples/access-overlay.example.json").read_text())
        self.assertLessEqual(len(example["quota_pools"]), 3)
        self.assertLess(len(json.dumps(example)), 12000)
        validate = subprocess.run(["bash", str(ROOT / "scripts/roster.sh"), "validate"], text=True,
                                  capture_output=True, env=dict(os.environ, ACCESS_OVERLAY=str(
                                      ROOT / "examples/access-overlay.example.json")))
        self.assertEqual(validate.returncode, 0, validate.stdout + validate.stderr)


if __name__ == "__main__":
    unittest.main()
