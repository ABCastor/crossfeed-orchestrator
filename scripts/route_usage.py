"""Display-only counts of distinct terminal jobs. Never infer provider allowance from job counts."""
import datetime as dt
import json
import os
import re
from pathlib import Path


PERIOD = 7
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,149}')


def project(roster, state_dir, now, chat_file=None):
    # A subscription-only installation has no job inventory or ledger. Do not invent
    # Studio/Codex rows or read this machine's gateway for that deployment.
    if not roster.get('lanes') and not roster.get('chatgpt_gateway') and not (state_dir / 'runs.jsonl').exists():
        return {'period_days': PERIOD, 'rows': []}
    start = now - PERIOD * 86400
    rows, labels, latest = {}, {}, {}

    def row(route, selector, name):
        return rows.setdefault((route, selector), dict(route=route, selector=selector, name=name,
                               jobs=0, completed=0, refused=0, observed_model=None, configured_model=None))

    row('studio', 'studio-repo', 'Google AI Studio')
    row('codex', 'codex', 'Codex CLI')
    for lane in roster.get('lanes', []):
        sel = lane.get('selector') or ''
        if not ID.fullmatch(sel):
            continue
        if lane.get('harness') == 'chatgpt-chat' and lane.get('worker_label'):
            labels[lane['worker_label']] = sel
            card = roster.get('model_cards', {}).get(lane.get('model_key'), {})
            row('chatgpt-web', sel, card.get('name') or sel)
        elif lane.get('harness') == 'agy' and sel.startswith('gemini-') and lane.get('admission_status') == 'active':
            row('antigravity', sel, sel)

    def count(r, stamp, status, model=None, configured=None):
        r['jobs'] += 1
        r['completed'] += int(status in ('ok', 'completed'))
        r['refused'] += int(status in ('rate_limited', 'quota_blocked'))
        key = (r['route'], r['selector'])
        if latest.get(key, 0) <= stamp:
            latest[key] = stamp
            r['configured_model'] = configured if isinstance(configured, str) and ID.fullmatch(configured) else None
            r['observed_model'] = model if isinstance(model, str) and ID.fullmatch(model) else None

    def unknown(browser):
        for r in rows.values():
            if (r['route'] == 'chatgpt-web') == browser:
                r.update(jobs=None, completed=None, refused=None, observed_model=None, configured_model=None)

    seen = set()
    try:
        with (state_dir / 'runs.jsonl').open() as f:
            for line in f:
                d = json.loads(line)
                h = d.get('harness')
                if h not in ('agy', 'codex', 'studio-repo') or not d.get('ended_at') or not d.get('run_id'):
                    continue
                stamp = dt.datetime.fromisoformat(d['ended_at'].replace('Z', '+00:00')).timestamp()
                if not start < stamp <= now or d['run_id'] in seen:
                    continue
                seen.add(d['run_id'])
                sel = d.get('selector') or ''
                if h == 'agy' and sel.startswith('gemini-') and ID.fullmatch(sel):
                    r = row('antigravity', sel, sel)
                elif h != 'agy':
                    r = rows[('studio', 'studio-repo') if h == 'studio-repo' else ('codex', 'codex')]
                else:
                    continue
                count(r, stamp, d.get('status'), d.get('actual_model') if d.get('identity_source') == 'provider' else None,
                      d.get('configured_model') or d.get('selected_model'))
    except (OSError, ValueError, TypeError, AttributeError):
        unknown(False)

    if chat_file is None:
        # Never mix this machine's private gateway receipts into another service's roster.
        gateway = (roster.get('chatgpt_gateway') or {}).get('lane_template', {}).get('transport', {})
        if gateway.get('api_base', '').rstrip('/') not in ('http://127.0.0.1:4319/v1', 'http://localhost:4319/v1'):
            unknown(True)
            return {'period_days': PERIOD, 'rows': sorted(rows.values(), key=lambda r: (r['route'], r['selector']))}
        chat_file = Path(os.environ.get('CROSSFEED_HOME') or Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'crossfeed-chat')/'receipts.json'
    try:
        with chat_file.open() as f:
            data = json.load(f)
        if data['version'] != 1 or not isinstance(data['receipts'], list):
            raise ValueError('unsupported receipts')
        # Gateway replaces a job's prior state by request ID. Never add wrapper runs to these counts.
        for d in {d['request']: d for d in data['receipts']}.values():
            stamp = (d.get('finish_at') or 0) / 1000
            if start < stamp <= now and d['label'] in labels:
                sel = labels[d['label']]
                count(row('chatgpt-web', sel, sel), stamp, d['outcome'], configured=sel)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        unknown(True)
    return {'period_days': PERIOD, 'rows': sorted(rows.values(), key=lambda r: (r['route'], r['selector']))}
