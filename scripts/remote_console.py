#!/usr/bin/env python3
"""The normal operator dashboard behind Cloudflare Access; never a public listener."""
from __future__ import annotations

import argparse
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from . import console
else:
    import console


def https_host(origin):
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or parsed.path or parsed.fragment or parsed.query or
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", parsed.netloc)):
        raise ValueError("An exact HTTPS origin without a path or port is required.")
    return parsed.netloc


class AccessIdentity:
    """Verify Access application tokens at the origin as well as at the edge."""
    def __init__(self, team, audience, owner):
        import jwt  # optional; a missing library stops startup, never opens access
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", team) or not re.fullmatch(r"[a-fA-F0-9]{64}", audience):
            raise ValueError("Supply the Access team and the application audience tag.")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+", owner):
            raise ValueError("Supply the exact operator email.")
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.keys = jwt.PyJWKClient(self.issuer + "/cdn-cgi/access/certs", timeout=4)
        self.jwt, self.audience, self.owner = jwt, audience, owner

    def __call__(self, headers):
        entries = headers.get_all("Cf-Access-Jwt-Assertion", [])
        if len(entries) != 1 or len(entries[0]) > 16384:
            return False
        try:
            token = entries[0]
            key = self.keys.get_signing_key_from_jwt(token)
            claims = self.jwt.decode(token, key.key, algorithms=["RS256"], issuer=self.issuer,
                                     audience=self.audience, options={"require": ["exp", "iat", "sub", "email"]})
            return claims.get("type") == "app" and claims["email"] == self.owner
        except (self.jwt.PyJWTError, ValueError, TypeError, OSError):
            return False


class RemoteConsole(console.Console):
    def __init__(self, overlay, state, port, origin, identity):
        self.hostname = https_host(origin)
        super().__init__(overlay, state, port)
        self.origin, self.identity = origin, identity
        # The local dashboard's credentials never cross this interface.
        self.form_token = secrets.token_urlsafe(32)

    def host_ok(self, headers):
        return headers.get_all("Host", []) == [self.hostname]

    def local_origins(self):
        return {self.origin}

    def signed_in(self, headers):
        return self.identity(headers)


def handler(app):
    base = console.make_handler(app)

    class Remote(base):
        def _refuse(self, status, title, text):
            if status == 401:
                text = "Reopen the dashboard and sign in through the access gateway."
            super()._refuse(status, title, text)

        def do_GET(self):
            if not app.host_ok(self.headers):
                return self._refuse(421, "Wrong host", "Use the configured dashboard address.")
            path = urlsplit(self.path).path
            if path == "/login":
                return self._refuse(404, "Not here", "This dashboard signs in through its access gateway.")
            # Base requires signed_in for every dashboard document. Static assets
            # normally bypass the loopback cookie; protect them remotely as well.
            if path.startswith("/static/") and not app.signed_in(self.headers):
                return self._refuse(401, "Signed out", "Sign in to the dashboard.")
            super().do_GET()

    return Remote


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--team", required=True)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--port", type=int, default=18768)
    parser.add_argument("--overlay", type=Path, default=console.fleetctl.DEFAULT_OVERLAY)
    parser.add_argument("--state-dir", type=Path, default=console.fleetctl.DEFAULT_STATE_DIR)
    args = parser.parse_args()
    app = RemoteConsole(args.overlay.expanduser(), args.state_dir.expanduser(), args.port, args.origin,
                        AccessIdentity(args.team, args.audience, args.owner))
    # No port fallback: a connector must reach exactly the service it was configured for.
    with console._Server(("127.0.0.1", args.port), handler(app)) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
