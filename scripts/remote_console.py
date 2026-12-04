#!/usr/bin/env python3
"""The normal operator dashboard behind Tailscale Serve or Cloudflare Access; never a public listener."""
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


class ServeIdentity:
    """Serve removes client-supplied identity headers before adding its own."""
    def __init__(self, owner):
        if not re.fullmatch(r"[^\s,@]+@[^\s,@]+", owner):
            raise ValueError("Supply the exact Tailscale operator login email.")
        self.owner = owner

    def __call__(self, headers):
        return headers.get_all("Tailscale-User-Login", []) == [self.owner]


class LoopbackServer(console._Server):
    def verify_request(self, request, client_address):
        return client_address[0] == "127.0.0.1"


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
                # Static assets also require authentication. Do not fetch a stylesheet
                # (or render the dashboard controls) just to explain how to sign back in.
                if self.command == "POST":
                    self.close_connection = True
                skin = console.phone_view
                page = ('<!doctype html><html lang="en"><head translate="no"><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>Signed out · Crossfeed</title><style>{skin.CSS}</style></head>'
                        '<body><main class="message"><h1>Signed out</h1>'
                        '<p>Reopen the dashboard and sign in through the access gateway.</p></main></body></html>')
                return self._send(status, page.encode(), "text/html; charset=utf-8",
                                  {"Connection": "close"} if self.close_connection else None, csp=skin.CSP)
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
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--team", help="Cloudflare Access team slug")
    provider.add_argument("--tailscale", action="store_true", help="trust only a dedicated local Serve proxy")
    parser.add_argument("--audience", help="Cloudflare Access application audience tag")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--port", type=int, help="default: 18768 for Cloudflare, 18769 for Tailscale")
    parser.add_argument("--overlay", type=Path, default=console.fleetctl.DEFAULT_OVERLAY)
    parser.add_argument("--state-dir", type=Path, default=console.fleetctl.DEFAULT_STATE_DIR)
    args = parser.parse_args()
    if bool(args.team) != (args.audience is not None):
        parser.error("--audience is required with --team and not valid with --tailscale")
    port = args.port if args.port is not None else (18769 if args.tailscale else 18768)
    if port == 8768 or (args.tailscale and port == 18768):
        parser.error("Use a dedicated remote port, not the desktop or Cloudflare listener's port.")
    identity = ServeIdentity(args.owner) if args.tailscale else AccessIdentity(args.team, args.audience, args.owner)
    app = RemoteConsole(args.overlay.expanduser(), args.state_dir.expanduser(), port, args.origin, identity)
    # No port fallback: a connector must reach exactly the service it was configured for.
    with LoopbackServer(("127.0.0.1", port), handler(app)) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
