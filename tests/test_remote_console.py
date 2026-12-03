"""Verify the same live dashboard reads and writes behind an owner-only HTTPS origin."""
import contextlib
import http.client
import json
import os
import re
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
        self.server = remote.console._Server(("127.0.0.1", 0), remote.handler(self.app))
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
