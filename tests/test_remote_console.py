"""Verify the same live dashboard reads and writes behind an owner-only HTTPS origin."""
import contextlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from scripts import remote_console as remote
from tests.test_console import base_overlay

HOST = "dashboard.example.test"
ORIGIN = "https://" + HOST


class RemoteDashboardTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"FLEET_NO_AUTO_REFRESH": "1", "HOME": str(root),
                                                    "XDG_CONFIG_HOME": str(root / "config")}))
        overlay = root / "overlay.json"
        overlay.write_text(json.dumps(base_overlay()))
        self.app = remote.RemoteConsole(overlay, root, 0, ORIGIN,
                                        lambda h: h.get_all("Cf-Access-Jwt-Assertion", []) == ["test-operator"])
        self.server = remote.LoopbackServer(("127.0.0.1", 0), remote.handler(self.app))
        stack.callback(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        stack.callback(self.server.shutdown)

    def request(self, method, path, *, signed=True, host=HOST, origin=ORIGIN, fields=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=8)
        try:
            headers = {"Host": host, "Origin": origin}
            if signed:
                headers["Cf-Access-Jwt-Assertion"] = "test-operator"
            conn.request(method, path, urlencode(fields) if fields else None, headers=headers)
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    def test_operator_reads_normal_console_and_changes_a_real_fixture_switch(self):
        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'/level', page)
        token = re.search(rb'name="t" value="([^"]+)"', page).group(1).decode()
        fields = {"pool": "claude", "level": "high", "t": token}
        self.assertEqual(self.request("POST", "/level", fields=dict(fields, t=""))[0], 403)
        for kwargs in ({"signed": False}, {"origin": "https://other.example.test"}, {"host": "localhost"}):
            self.assertIn(self.request("POST", "/level", fields=fields, **kwargs)[0], (401, 403, 421))
            self.assertNotEqual(remote.console.fleetctl.pool_level(remote.console.fleetctl.load_json(
                                    self.app.state_dir / "runtime.json", {}) or {}, "claude"), "high")
        self.assertEqual(self.request("POST", "/level", fields=fields)[0], 303)
        state = remote.console.fleetctl.load_json(self.app.state_dir / "runtime.json", {})
        self.assertEqual(remote.console.fleetctl.pool_level(state, "claude"), "high")
        status, data = self.request("GET", "/snapshot")
        self.assertEqual(status, 200)
        self.assertEqual(next(p["level"] for p in json.loads(data)["pools"] if p["pool"] == "claude"), "high")

    def test_overview_reuses_the_authenticated_panel(self):
        for path in ("/overview", "/panel.json", "/static/panel/model.js"):
            self.assertEqual(self.request("GET", path, signed=False)[0], 401)
            self.assertEqual(self.request("GET", path, host="localhost")[0], 421)
            self.assertEqual(self.request("GET", path)[0], 200)
        page = self.request("GET", "/overview")[1]
        self.assertIn(b'href="/overview" aria-current="page"', page)
        self.assertIn(b'/static/panel/panel.js', page)

    def test_local_login_is_not_an_alternative_and_assets_require_identity(self):
        self.assertEqual(self.request("GET", "/login", signed=False)[0], 404)
        for path in ("/", "/panel.json", "/static/console.css"):
            self.assertEqual(self.request("GET", path, signed=False)[0], 401)


    def test_serve_owner_can_open_dashboard_and_no_other_login_can_read_or_write(self):
        self.app.identity = remote.ServeIdentity("you@example.com")
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=8)
        self.addCleanup(conn.close)

        def request(method, path, headers):
            conn.request(method, path, headers={"Host": HOST, "Origin": ORIGIN, **headers})
            response = conn.getresponse()
            return response.status, response.read()

        owner = {"Tailscale-User-Login": "you@example.com"}
        status, page = request("GET", "/", owner)
        self.assertEqual(status, 200)
        self.assertIn(b'/level', page)
        self.assertEqual(request("GET", "/", dict(owner, Host="localhost"))[0], 421)
        for headers in ({}, {"Tailscale-User-Login": "other@example.com"},
                        {"Cf-Access-Jwt-Assertion": "test-operator"}):
            self.assertEqual(request("GET", "/", headers)[0], 401)
            self.assertEqual(request("GET", "/static/console.css", headers)[0], 401)
            self.assertEqual(request("POST", "/level", headers)[0], 401)
        self.assertFalse(self.server.verify_request(None, ("192.0.2.1", 12345)))


class ServeConfigTests(unittest.TestCase):
    def test_ambiguous_owner_headers_are_rejected(self):
        identity = remote.ServeIdentity("you@example.com")
        headers = Message()
        headers["Tailscale-User-Login"] = "you@example.com"
        headers["Tailscale-User-Login"] = "you@example.com"
        self.assertFalse(identity(headers))
        with self.assertRaises(ValueError):
            remote.ServeIdentity("*")

    def test_cli_delegates_to_remote_and_refuses_mixed_modes_or_unsafe_ports(self):
        cli = Path(__file__).resolve().parents[1] / "scripts/crossfeed_cli.py"
        cmd = [sys.executable, str(cli), "remote"]
        help_text = subprocess.check_output(cmd + ["--help"], text=True, timeout=10)
        self.assertIn("--tailscale", help_text)
        for options in (("--tailscale", "--team", "test"), ("--tailscale", "--audience", "abc"),
                        ("--team", "test"), ("--tailscale", "--port", "8768"),
                        ("--tailscale", "--port", "18768")):
            result = subprocess.run(cmd + ["--origin", ORIGIN, "--owner", "you@example.com", *options],
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2, result.stderr)


class SignedIdentityTests(unittest.TestCase):
    def test_checks_real_signature_identity_expiry_audience_and_issuer(self):
        try:
            import jwt
            from cryptography.hazmat.primitives.asymmetric import rsa
        except ImportError:
            self.skipTest("optional remote-console dependency: PyJWT[crypto]")
        identity = remote.AccessIdentity("fixture", "a" * 64, "owner@example.test")
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        claims = {"sub": "fixture-user", "email": "owner@example.test", "iss": identity.issuer,
                  "exp": now + 60, "iat": now, "aud": identity.audience, "type": "app"}
        with patch.object(identity.keys, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=private.public_key())):
            for delta, allowed in (({}, True), ({"email": "other@example.test"}, False),
                                   ({"type": "org"}, False), ({"exp": now-1}, False), ({"iss": "elsewhere"}, False), ({"aud": "wrong"}, False)):
                headers = Message()
                headers["Cf-Access-Jwt-Assertion"] = jwt.encode(dict(claims, **delta), private, algorithm="RS256")
                self.assertEqual(identity(headers), allowed)
            other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            headers = Message()
            headers["Cf-Access-Jwt-Assertion"] = jwt.encode(claims, other, algorithm="RS256")
            self.assertFalse(identity(headers))
            self.assertFalse(identity(Message()))
