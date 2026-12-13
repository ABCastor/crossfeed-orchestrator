"""One phone-size read-only view, served separately on a private Unix socket."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import http.server
import json
import os
import re
import signal
import socketserver
import stat
from pathlib import Path

try:
    import mac_readings
    import quota_split
    import sharing
except ImportError:  # imported from the console as scripts.phone_view
    from scripts import mac_readings, quota_split, sharing

# Self-contained: the private read-only listener does not serve any static assets.
CSS = """html{color-scheme:light dark;font:13px/1.45 Face,"Commissioner",system-ui,sans-serif;
 --ink:light-dark(#14130f,#ece9e2);--quiet:light-dark(#5e594e,#b4afa6);--tile:light-dark(white,#22211d);
 --rule:light-dark(#e2ddd2,#36332d);background:light-dark(#efede6,#131210);color:var(--ink)}
.message{background:var(--tile);border:1px solid var(--rule);border-radius:8px;padding:12px}body{max-width:38rem;margin:auto;padding:16px}h1{font-size:18px;margin:0}h2{font-size:14px;margin:16px 0 6px}
p{margin:4px 0;color:var(--quiet)}ul,pre{background:var(--tile);border:1px solid var(--rule);border-radius:8px;
 padding:0 12px;margin:0;list-style:none}li{padding:9px 0}li+li{border-top:1px solid var(--rule)}
.line{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
strong{font-weight:600;overflow-wrap:anywhere}.reading{font-variant-numeric:tabular-nums;white-space:nowrap}
small{display:block;color:var(--quiet);font-size:12px}pre{padding:12px;white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
button,a.go{display:inline-flex;align-items:center;min-height:44px;font:inherit;color:light-dark(#006770,#5db3ba)}
button{border:1px solid var(--rule);background:var(--tile);padding:0 12px;border-radius:6px;margin-top:6px}"""
CSS_HASH = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
CSP = f"default-src 'none'; style-src 'sha256-{CSS_HASH}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# The share page's one script: the phone's own share sheet, else the clipboard. It reads only the text on the page.
SHARE_SCRIPT = ("for(const b of document.querySelectorAll('[data-share]')){b.onclick=async()=>{"
                "const t=document.getElementById(b.dataset.share).textContent;"
                "try{if(navigator.share){await navigator.share({text:t});return}}catch(e){if(e&&e.name==='AbortError')return}"
                "try{await navigator.clipboard.writeText(t);b.textContent='Copied'}catch(e){b.textContent='Select the text and copy'}}}")
SCRIPT_HASH = base64.b64encode(hashlib.sha256(SHARE_SCRIPT.encode()).digest()).decode()
SHARE_CSP = CSP.replace("frame-ancestors", f"script-src 'sha256-{SCRIPT_HASH}'; frame-ancestors")
LOGIN = re.compile(r"[!-~]{1,320}\Z")


def cached_snapshot(fleet, overlay: Path, state: Path) -> dict:
    """The same projection as `glance --json --no-refresh`; no discovery or refresh."""
    roster = fleet.read_overlay(overlay, state, discover=False)
    runtime = fleet.load_json(state / 'runtime.json', {}) or {}
    overview = fleet.fleet_overview(roster, runtime, state)
    return fleet.glance_payload(overlay, roster, overview, fleet.resolve_lead_pool(roster, None), state)


def cached_share(fleet, overlay: Path, state: Path) -> dict:
    """Who owes what, from the saved readings only; no discovery, no refresh, no background scan."""
    import time
    roster = fleet.read_overlay(overlay, state, discover=False)
    runtime = fleet.load_json(state / 'runtime.json', {}) or {}
    overview = fleet.fleet_overview(roster, runtime, state, refresh_extras=False)
    ledger = fleet.subscriptions.view(fleet.subscriptions.path_for(overlay), roster, overview, state_dir=state)
    return sharing.build(ledger, overview, time.time())


def render_share(model: dict) -> str:
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<title>Crossfeed · Share</title><style>{CSS}</style></head>',
           '<body><main><h1>Share</h1><p>Copy a card and send it. Read only.</p>']
    if model.get('unavailable'):
        out.append('<p>The subscriptions file is unreadable.</p>')
    elif not model.get('people'):
        out.append('<p>Nothing to share yet. Enter prices and shares in the console, under Settings.</p>')
    for person in model.get('people', []):
        key = html.escape(person['key'])
        name = html.escape(person['name'] if not person['self'] else 'My own summary')
        out.append(f'<h2>{name}</h2><pre id="card-{key}">{html.escape(sharing.card_text(model, person["key"]))}</pre>'
                   f'<button type="button" data-share="card-{key}">Share</button>')
    out.append('<p><a class="go" href=".">Back</a></p>')
    out.append(f'</main><script>{SHARE_SCRIPT}</script></body></html>')
    return ''.join(out)


def render(snapshot: dict, show: str = 'left') -> str:
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<title>Crossfeed</title><style>{CSS}</style></head>',
           '<body><main><h1>Crossfeed</h1><p>Saved readings · read only</p><h2>Quotas</h2><ul>']
    for pool in snapshot['pools']:
        used = pool['used_percent']
        stale = pool.get('gauge_error') or pool.get('stale_age_s') is not None
        if used is None:
            value = 'Not read' if pool['measured'] or stale else 'No quota window'
        else:
            value = f'{used}% used' if show == 'used' else f'{100 - used}% left'
        out.append(f'<li><div class="line"><strong>{html.escape(pool["name"] or "Pool")}</strong>'
                   f'<span class="reading">{value}</span></div>')
        if used is not None:
            reset = f'Resets {pool["resets"]}' if pool['resets'] else 'Reset unknown'
            details = [reset, (pool.get('pace') or {}).get('words'), 'Stale' if stale else None]
            out.append(f'<small>{html.escape(" · ".join(filter(None, details)))}</small>')
            for lim in pool.get('limits') or ():
                split = quota_split.summary_line(lim.get('attribution'))
                if split:
                    out.append(f'<small>{html.escape(split)}</small>')
                    break
        out.append('</li>')
    if not snapshot['pools']:
        out.append('<li>No pools configured</li>')
    out.append('</ul><h2>Monthly subscriptions</h2>')
    spend = snapshot['subscription_spend']
    if spend['unavailable']:
        out.append('<p>Spend unavailable</p>')
    elif not spend['monthly']:
        out.append('<p>No prices entered</p>' if spend['unpriced'] else '<p>No subscriptions configured</p>')
    else:
        out.append('<ul>')
        for row in spend['monthly']:
            total = html.escape(f'{row["currency"]} {row["total"]}')
            own = html.escape(f'{row["currency"]} {row["operator"]}') if row['operator'] is not None else 'not set'
            out.append(f'<li><strong>{total}</strong><small>Your share: {own}</small></li>')
        out.append('</ul>')
        if (usd := spend.get('usd')):
            own = f' · yours ${usd["operator"]}' if usd.get('operator') is not None else ''
            out.append(f'<p>≈ ${html.escape(usd["total"])} a month{html.escape(own)}'
                       f' · rates {html.escape(usd["rates_as_of"])}</p>')
        if spend['unpriced']:
            out.append(f'<p>Partial total · {spend["unpriced"]} without a price</p>')
        out.append('<p><a class="go" href="share">Share costs</a></p>')
    out.append('</main></body></html>')
    return ''.join(out)


def operator_login(path: Path) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('phone config is not private')
        data = handle.read(4097)
    if len(data) > 4096:
        raise ValueError('phone config is too large')
    cfg = json.loads(data)
    login = cfg.get('operator_login') if isinstance(cfg, dict) else None
    if not isinstance(login, str) or not LOGIN.fullmatch(login):
        raise ValueError('operator login is missing')
    return login


def make_handler(login, snapshot, share=None, readings=None):
    class Phone(http.server.BaseHTTPRequestHandler):
        server_version = 'Crossfeed'
        sys_version = ''
        timeout = 5

        def log_message(self, format, *args):
            pass  # request paths and identity headers do not enter logs

        def send_page(self, status, body, media='text/plain; charset=utf-8', csp=CSP):
            data = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', media)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('Content-Security-Policy', csp)
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)

        def do_GET(self):
            identities = self.headers.get_all('Tailscale-User-Login') or []
            if len(identities) != 1 or not LOGIN.fullmatch(identities[0]) or not hmac.compare_digest(identities[0], login):
                self.send_page(403, 'Crossfeed is available only to the configured tailnet login.\n')
                return
            if self.path in {'/readings.json', '/crossfeed/readings.json'} and readings:
                try:
                    body = json.dumps(readings(), sort_keys=True)
                except Exception:
                    self.send_page(503, 'Readings unavailable.\n')
                    return
                self.send_page(200, body, 'application/json', CSP)
                return
            sharing_page = self.path in {'/share', '/crossfeed/share', '/share/', '/crossfeed/share/'}
            if self.path not in {'/', '/crossfeed', '/crossfeed/'} and not (sharing_page and share):
                self.send_page(404, 'Not found.\n')
                return
            try:
                body = render_share(share()) if sharing_page else render(snapshot())
            except Exception:  # the read failure may include local paths or config values
                self.send_page(503, 'Readings unavailable.\n')
                return
            self.send_page(200, body, 'text/html; charset=utf-8', SHARE_CSP if sharing_page else CSP)

        do_HEAD = do_GET

        def do_POST(self):
            self.send_page(405, 'Read only.\n')

    return Phone


class PhoneServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


class LoopbackPhoneServer(socketserver.ThreadingTCPServer):
    # The macOS Tailscale app cannot reach a user's Unix socket, so Serve can proxy to loopback.
    # Any local process can already run fleetctl, so loopback exposes nothing new.
    daemon_threads = True
    allow_reuse_address = True


def open_loopback_server(port: int, login: str, snapshot, share=None, readings=None):
    if not 1024 <= port <= 65535:
        raise ValueError('loopback port must be 1024-65535')
    return LoopbackPhoneServer(('127.0.0.1', port), make_handler(login, snapshot, share, readings))


def open_server(path: Path, login: str, snapshot, share=None, readings=None):
    if not path.is_absolute():
        raise ValueError('socket path must be absolute')
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError('socket directory must be private')
    server = PhoneServer(str(path), make_handler(login, snapshot, share, readings))
    try:
        path.chmod(0o600)
    except OSError:
        server.server_close()
        raise
    return server


def main() -> int:
    import fleetctl

    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--config', required=True, type=Path)
    where = args.add_mutually_exclusive_group(required=True)
    where.add_argument('--socket', type=Path)
    where.add_argument('--loopback-port', type=int)
    args.add_argument('--overlay', type=Path, default=fleetctl.DEFAULT_OVERLAY)
    args.add_argument('--state-dir', type=Path, default=fleetctl.DEFAULT_STATE_DIR)
    cfg = args.parse_args()
    overlay, state = cfg.overlay.expanduser(), cfg.state_dir.expanduser()
    try:
        login = operator_login(cfg.config.expanduser())
        view = lambda: cached_snapshot(fleetctl, overlay, state)
        cards = lambda: cached_share(fleetctl, overlay, state)
        def shared():
            # The token block is a nicety: an unreadable overlay shares the readings without it.
            try:
                roster = fleetctl.read_overlay(overlay, state, discover=False)
            except (ValueError, OSError):
                roster = None
            return mac_readings.export(state, roster=roster)
        server = (open_loopback_server(cfg.loopback_port, login, view, cards, shared) if cfg.loopback_port
                  else open_server(cfg.socket, login, view, cards, shared))
    except (ValueError, OSError, RecursionError):
        print('Crossfeed phone view needs a private mode-600 config and an unused socket in a mode-700 directory.')
        return 2

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if cfg.socket:
            cfg.socket.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
