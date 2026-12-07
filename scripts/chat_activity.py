"""Display-only browser conversation counts. No allowance, routing, message text or IDs leave this reader."""
import datetime as dt
import json
import os
import re
from pathlib import Path


def _read(path):
    with path.open('rb') as f:
        raw = f.read(12_000_001)
    if len(raw) > 12_000_000:
        raise ValueError('oversized ledger')
    return json.loads(raw)


def _row(days, today):
    return {'today': days.get(today, 0), 'seven_days': sum(days.get(today-dt.timedelta(days=i), 0) for i in range(7))}


def _gpt(root, today):
    doc = _read(root/'chat-starts.json')
    if doc['version'] != 1 or type(doc['since']) is not int or doc['since'] <= 0:
        raise ValueError('unknown counters')
    days = {}
    for key, n in doc['days'].items():
        if type(n) is not int or n < 0:
            raise ValueError('invalid count')
        days[dt.date.fromisoformat(key)] = n
    return {**_row(days, today), 'since': dt.datetime.fromtimestamp(doc['since']/1000).astimezone().isoformat(timespec='minutes')}


def _gemini(root, today):
    ledger = _read(root/'studio'/'studio-ledger.json')
    sources, finals = ledger['sources'], ledger.get('finalSeen', {})
    days = {}
    for key in sources.keys() | finals.keys():
        if not re.fullmatch(r'drive:[A-Za-z0-9_-]{10,128}', key):
            continue
        dates = [dt.datetime.fromisoformat(r['at'].replace('Z','+00:00')) for r in sources.get(key, {}).get('requests', {}).values()]
        if key in finals:
            dates.append(dt.datetime.fromisoformat(finals[key].replace('Z','+00:00')))
        if dates:
            first = min(dates).astimezone().date()
            days[first] = days.get(first, 0) + 1
    return _row(days, today)


def view(roster, now, root=None):
    # The local deployment only. A guest roster must not inherit its host's private activity.
    transport = (roster.get('chatgpt_gateway') or {}).get('lane_template', {}).get('transport', {})
    if transport.get('api_base', '').rstrip('/') not in ('http://127.0.0.1:4319/v1', 'http://localhost:4319/v1'):
        return None
    root = root or Path(os.environ.get('CROSSFEED_HOME') or Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'crossfeed-chat')
    rows = {}
    for key, read in [('gpt', _gpt), ('gemini', _gemini)]:
        try:
            rows[key] = read(root, now.astimezone().date())
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            rows[key] = None  # missing/unreadable isn't a measured zero
    return rows
