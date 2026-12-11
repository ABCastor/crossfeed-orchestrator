"""Local Pi activity, not jobs, provider balances, invoices or reset clocks.

Call refresh only for an explicitly selected Pi sessions directory. summary never
opens a journal. Cursors and hashed event keys live in an owner-only cache.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from pathlib import Path

DAYS = 7  # existing /usage observation window
HISTORY_DAYS = 30
# Pi provider identities, not the vendor named by the selected model.
POOLS = {'openai': 'codex', 'openai-codex': 'codex', 'claude-bridge': 'claude',
         'github-copilot': 'github-copilot-student', 'opencode-go': 'opencode-go',
         'google': 'gemini-metered', 'openrouter': 'openrouter-free'}
MAX_LINE = 2 << 20
SLICE = 2 << 20
BUDGET = 32 << 20
MAX_ENTRIES = 50_000
METER_WARM_BUDGET = 96 << 20  # one-time, in addition to the normal bounded forward replay
METER_WARM_TAIL = 20 << 20
TOKEN_FIELDS = ('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens')
GOOGLE_MODEL = re.compile(r'(?:gemini|gemma|imagen|veo|lyria|aqa)(?:-[a-z0-9.]{1,16}){0,8}')


def credential_id(value):
    """An explicitly stamped local ID, never a secret or a credential inferred at scan time."""
    return value if isinstance(value, str) and re.fullmatch(r'[a-z0-9]{4}', value) else None


def _google_details(message, usage):
    model = message.get('model')
    model = model if isinstance(model, str) and len(model) <= 80 and GOOGLE_MODEL.fullmatch(model) else None
    cost = usage.get('cost')
    total = cost.get('total') if isinstance(cost, dict) else None
    # Pi initializes unsupported tariffs to all zero. A zero needs an explicit pricing signal.
    if not (type(total) in (int, float) and 0 <= total < 1e9) or (total == 0 and cost.get('priced') is not True):
        total = None
    return model, total, credential_id(message.get('credential_id'))


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def _stamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return int(parsed.timestamp()) if parsed.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def _id(value):
    return isinstance(value, str) and 0 < len(value) <= 512


def _events(entry, now):
    if not isinstance(entry, dict) or entry.get('type') != 'message':
        return
    stamp = _stamp(entry.get('timestamp'))
    if stamp is None or not now - HISTORY_DAYS * 86400 < stamp <= now:
        return
    m = entry.get('message')
    if not isinstance(m, dict):
        return
    details = m.get('details'); calls = details.get('calls') if isinstance(details, dict) else None
    tool_result = m.get('role') == 'toolResult'
    if (tool_result and m.get('toolName') in ('jev_find_tools','jev_find_skill')
            and m.get('isError') is False and isinstance(details,dict)
            and details.get('fallbackUsed') is False and isinstance(details.get('candidates'),list)
            and details['candidates'] and _id(m.get('toolCallId'))):
        # The extension evaluates all candidates in one call. Empty sets and local fallbacks do not prove usage.
        yield (_digest('jev-discovery',m['toolCallId']), 'discovery', stamp, *(None for _ in range(len(TOKEN_FIELDS) + 3)))
    if tool_result and m.get('toolName') == 'codemode' and isinstance(calls, list):
        for c in calls:
            if (isinstance(c, dict) and c.get('name') == 'models.classify' and c.get('status') == 'ok'
                    and c.get('args') == 'typesafe/jev-latest' and _id(c.get('id'))):
                yield (_digest('jev', c['id']), 'jev', stamp, *(None for _ in range(len(TOKEN_FIELDS) + 3)))
    u = m.get('usage')
    provider = m.get('provider')
    if not (m.get('role') == 'assistant' and isinstance(provider, str) and provider in POOLS
            and (provider != 'google' or m.get('api') == 'google-generative-ai') and isinstance(u, dict)):
        return
    counts = [v if type(v) is int and 0 <= v < 1 << 40 else None for v in (u.get(k) for k in TOKEN_FIELDS)]
    if not any(counts):
        return
    # Provider aliases for the same OAuth pool can carry the very same response.
    namespace = 'openai' if provider == 'openai-codex' else provider
    if _id(m.get('responseId')):
        key = _digest(namespace + '-response', m['responseId'])
    elif _id(entry.get('id')):
        key = _digest(namespace + '-message', entry['id'], entry['timestamp'])
    else:
        return
    details = _google_details(m, u) if provider == 'google' else (None, _usage_usd(u), None)
    yield (key, provider, stamp, *counts, *details)


def _usage_usd(usage):
    cost = usage.get('cost')
    total = cost.get('total') if isinstance(cost, dict) else None
    if type(total) in (int, float) and 0 < total < 1e9:
        return float(total)
    return None


def _cache(state, create=False):
    folder = Path(state) / 'pi-observations'
    if create:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Pi observation cache must be a private directory')
    path = folder / 'activity.sqlite3'
    if create and not path.exists():
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Pi observation cache must be a private regular file')
    return path


def _inventory(root, now):
    """Pi stores one level per project. Bound discovery too, and expose any coverage gap."""
    found = []; visited = 0; read_error = False
    stack = [(root, 0)]
    while stack:
        parent, depth = stack.pop()
        try:
            with os.scandir(parent) as entries:
                for e in entries:
                    visited += 1
                    if visited > MAX_ENTRIES:
                        return found, True, read_error
                    info = e.stat(follow_symlinks=False)
                    if info.st_uid != os.getuid():
                        continue
                    if depth == 0 and stat.S_ISDIR(info.st_mode):
                        stack.append((Path(e.path), 1))
                    elif (stat.S_ISREG(info.st_mode) and e.name.endswith('.jsonl')
                          and info.st_mtime >= now - HISTORY_DAYS * 86400):
                        found.append((_digest(info.st_dev, info.st_ino), Path(e.path), info))
        except OSError:
            read_error = True
    return found, False, read_error


def _tail(f, pos):
    start = max(0, pos - 128); f.seek(start)
    return hashlib.sha256(f.read(pos-start)).hexdigest()


DAILY_SQL = """SELECT route,date(t,'unixepoch','localtime'),
    sum(coalesce(nullif(e,0),coalesce(a,0)+coalesce(b,0)+coalesce(c,0)+coalesce(d,0)))
    FROM event WHERE t>? AND t<=? AND route NOT IN ('jev','discovery') GROUP BY 1,2"""


def _record_failure(state):
    # A full/locked database may be the failure itself. No paths or exception text on disk.
    try:
        marker = _cache(state).with_name('refresh-failed')
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except (OSError, ValueError):
        pass


UPSERT = '''INSERT INTO event VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(k) DO UPDATE SET model=coalesce(event.model,excluded.model),
        usd=coalesce(event.usd,excluded.usd), credential_id=coalesce(event.credential_id,excluded.credential_id)
    WHERE event.route='google' '''


def _open_journal(path, info):
    f = os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb')
    current = os.fstat(f.fileno())
    if (current.st_dev, current.st_ino, current.st_uid) != (info.st_dev, info.st_ino, os.getuid()) or not stat.S_ISREG(current.st_mode):
        f.close()
        raise OSError('Journal changed during scan')
    return f, current


def _warm_google_meter(db, files, now):
    """Prioritize today's journal tails on upgrade; the normal replay still fills older coverage."""
    today = dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    inspected = touched = 0
    recent = sorted((r for r in files if r[2].st_mtime >= today), key=lambda r: -r[2].st_mtime_ns)
    for _, path, info in recent[:32]:
        cap = min(METER_WARM_TAIL, METER_WARM_BUDGET - inspected)
        if cap <= 0:
            break
        try:
            f, current = _open_journal(path, info)
            with f:
                start = max(0, current.st_size - cap)
                f.seek(start)
                data = f.read(current.st_size - start)
            inspected += len(data)
            touched += 1
            lines = data.split(b'\n')
            for i in range(bool(start), len(lines) - 1):  # neither a split first line nor an unterminated last one
                line = lines[i]
                if b'google-generative-ai' not in line or len(line) > MAX_LINE:
                    continue
                try:
                    db.executemany(UPSERT, ((*e, 0) for e in _events(json.loads(line), now) if e[1] == 'google'))
                except (ValueError, UnicodeError, RecursionError):
                    pass  # the normal scan records coverage failures and skips
        except OSError:
            continue
    return inspected, touched


CURSOR_FIELDS = '''(k TEXT PRIMARY KEY, pos INTEGER, size INTEGER, mtime INTEGER,
    tail TEXT, dropping INTEGER, partial INTEGER, turn INTEGER, skipped INTEGER, touched INTEGER)'''


def _scan_files(db, files, now, budget, file_limit, *, replay=False, live_after=None):
    """One slice per queued journal; replay shares the read budget but not the live offsets."""
    table = 'meter_cursor' if replay else 'cursor'
    cursors = {k: v for k,*v in db.execute(f'SELECT * FROM {table}')}
    files = [r for r in files if r[0] in cursors] if replay else files
    pending = []; turn = max((v[6] for v in cursors.values()), default=0)
    for key,p,info in files:
        cur = cursors.get(key)
        if not cur or (info.st_size,info.st_mtime_ns) != (cur[1],cur[2]) or (not cur[5] and cur[0]<info.st_size):
            pending.append((cur[6] if cur else -1, key,p,info,cur))
    deferred = len(pending)
    processed = inspected = 0
    read_error = False
    for _, key,p,info,cur in sorted(pending,key=lambda r:(r[0],-r[3].st_mtime_ns,r[1])):
        if processed >= file_limit or inspected >= budget:
            break
        processed += 1; turn += 1
        try:
            handle, current = _open_journal(p, info)
            with handle as f:
                size=current.st_size; cap=min(SLICE,budget-inspected); read=0
                pos,drop,skips=(cur[0],cur[4],cur[7]) if cur else (0,0,0)
                if cur and (size < cur[1] or _tail(f,pos) != cur[3]):
                    pos=drop=skips=0
                f.seek(pos); partial=0
                while pos<size and read<cap:
                    line=f.readline(min(MAX_LINE+1,size-pos)); read+=len(line)
                    if not line: read_error=True; break
                    if not line.endswith(b'\n'):
                        if len(line)>MAX_LINE or drop:
                            if not drop: skips+=1
                            drop=1;pos+=len(line);continue
                        partial=1;break
                    pos+=len(line)
                    if drop: drop=0;continue
                    if replay and b'google-generative-ai' not in line:
                        continue
                    try:
                        entry = json.loads(line)
                        db.executemany(UPSERT, ((*event, int(live_after is not None and event[2] >= live_after))
                                               for event in _events(entry, now) if not replay or event[1] == 'google'))
                    except (ValueError,UnicodeError,RecursionError): skips+=1
                inspected+=read
                db.execute(f'INSERT OR REPLACE INTO {table} VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (key,pos,size,current.st_mtime_ns,_tail(f,pos),drop,partial,turn,skips,now))
                if pos==size: deferred-=1
        except OSError:
            read_error=True
    # An unchanged partial line remains pending until it is completed, even when not reread.
    scheduled = {v[1] for v in pending}
    tails = sum(bool(cursors[k][5]) for k,_,_ in files if k in cursors and k not in scheduled)
    return inspected, processed, deferred + tails, read_error


# BR-ROUTE-USAGE-003
def refresh(root, state, *, now=None, budget=BUDGET, file_limit=32):
    try:
        return _refresh(root,state,now=now,budget=budget,file_limit=file_limit)
    except (OSError, ValueError, KeyError, sqlite3.Error):
        _record_failure(state)
        raise


def _refresh(root, state, *, now, budget, file_limit):
    """One read slice per chosen journal, with at most MAX_LINE extra bytes per slice.

    The queue prefers least recently visited pending files. Growing, truncated,
    replaced or branched journals do not turn an already seen receipt into new use.
    Unterminated live records are retried after append. No inference or network.
    """
    now = int(time.time() if now is None else now)
    root = Path(root); ri = root.lstat()
    if not stat.S_ISDIR(ri.st_mode) or ri.st_uid != os.getuid():
        raise ValueError('Choose an owned Pi sessions directory')
    if budget <= 0 or file_limit <= 0:
        raise ValueError('Positive scan bounds required')
    path = _cache(state, True); warm_bytes = warm_files = 0
    db = sqlite3.connect(path, timeout=1)
    try:
        db.executescript(f'''CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cursor{CURSOR_FIELDS};
        CREATE TABLE IF NOT EXISTS event(k TEXT PRIMARY KEY, route TEXT, t INTEGER,
            a INTEGER,b INTEGER,c INTEGER,d INTEGER,e INTEGER);
        CREATE INDEX IF NOT EXISTS event_time ON event(t);''')
        db.execute('BEGIN IMMEDIATE')
        def put(k,v): db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',(k,str(v)))
        rootkey = _digest(ri.st_dev, ri.st_ino); old = db.execute("SELECT v FROM meta WHERE k='root'").fetchone()
        # BR-ROUTE-USAGE-003: a legacy cache proves its path only while its inode still matches.
        pathkey = _digest(str(root.resolve(strict=True)))
        bound = db.execute("SELECT v FROM meta WHERE k='root_path'").fetchone()
        if (bound and bound[0] != pathkey) or (not bound and old and old[0] != rootkey):
            raise ValueError('Use a separate state directory for a different Pi journal root')
        if old and old[0] != rootkey:
            db.execute('DELETE FROM cursor')  # replay; receipt keys do not depend on root or file identity
        put('root_path',pathkey)
        files, incomplete, read_error = _inventory(root, now)
        # Old cursors skipped non-Google turns. Replay once, preserving opt-in and receipt keys.
        if not db.execute("SELECT 1 FROM meta WHERE k='pool_tokens_v1'").fetchone():
            db.execute('DELETE FROM cursor')
            put('pool_tokens_v1', 1)
        upgrading = not db.execute("SELECT 1 FROM meta WHERE k='google_meter_v1'").fetchone()
        last = db.execute("SELECT v FROM meta WHERE k='scanned_at'").fetchone()
        if upgrading:
            for column, kind in (('model', 'TEXT'), ('usd', 'REAL'), ('credential_id', 'TEXT'), ('live', 'INTEGER')):
                db.execute(f'ALTER TABLE event ADD COLUMN {column} {kind}')
            if last:
                db.execute(f'CREATE TABLE meter_cursor{CURSOR_FIELDS}')
                db.execute('INSERT INTO meter_cursor SELECT k,0,-1,0,NULL,0,0,-1,0,touched FROM cursor WHERE pos>0')
                if budget >= 8 << 20 and file_limit >= 16:
                    warm_bytes, warm_files = _warm_google_meter(db, files, now)
                put('google_replay', 1)
            put('google_meter_v1', 1)
        replay = db.execute("SELECT 1 FROM meta WHERE k='google_replay'").fetchone()
        live_after = max(now - 3600, int(last[0])) if last and int(last[0]) < now and not upgrading else None
        put('root',rootkey); cutoff = now-HISTORY_DAYS*86400
        db.execute('DELETE FROM event WHERE t<=?',(cutoff,)); db.execute('DELETE FROM cursor WHERE touched<?',(cutoff-86400,))
        inspected, processed, pending, failed = _scan_files(db, files, now, budget, file_limit, live_after=live_after)
        if replay:
            scanned, touched, replay_pending, replay_failed = _scan_files(db, files, now, budget-inspected,
                                                                          file_limit-processed, replay=True)
            inspected += scanned; processed += touched; pending += replay_pending
            failed |= replay_failed
            if not (replay_pending or incomplete or replay_failed):
                db.execute('DROP TABLE meter_cursor')
                db.execute("DELETE FROM meta WHERE k='google_replay'")
        # Render paths read at most 30 small buckets per route, not every receipt.
        db.execute('CREATE TABLE IF NOT EXISTS daily(route TEXT, day TEXT, tokens INTEGER)')
        db.execute('DELETE FROM daily')
        db.execute('INSERT INTO daily '+DAILY_SQL,(cutoff,now))
        current_root = root.lstat()
        if (current_root.st_dev,current_root.st_ino) != (ri.st_dev,ri.st_ino):
            raise ValueError('Pi sessions directory changed during scan')
        put('read_error',int(read_error or failed))
        put('scanned_at',now); put('pending',pending); put('discovery_limited',int(incomplete)); put('files',len(files))
        db.commit()
        path.with_name('refresh-failed').unlink(missing_ok=True)
    finally: db.close()
    return {'bytes_read':inspected+warm_bytes,'files_touched':processed+warm_files,**summary(state,now=now)}


def summary(state, *, now=None):
    """Cheap local cache read. No cache is not zero. Missing token fields stay unknown."""
    now = int(time.time() if now is None else now)
    try:
        path = _cache(state); db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=.2)
        try:
            meta=dict(db.execute('SELECT k,v FROM meta')); at=int(meta['scanned_at']); n=int(meta['files'])
            skipped=db.execute('SELECT coalesce(sum(skipped),0) FROM cursor').fetchone()[0]
            rows={r[0]:r[1:] for r in db.execute('SELECT route,count(*),sum(a),sum(b),sum(c),sum(d),sum(e),count(a),count(b),count(c),count(d),count(e) FROM event WHERE t>? AND t<=? AND route IN (?,?,?) GROUP BY route',(now-DAYS*86400,now,'google','jev','discovery'))}
        finally: db.close()
        pending = int(meta['pending']); limited = int(meta['discovery_limited'])
        failed = meta.get('read_error') == '1' or path.with_name('refresh-failed').exists()
    except FileNotFoundError:
        return {'status':'error' if (Path(state)/'pi-observations').exists() else 'not_read','period_days':DAYS}
    except (OSError,ValueError,sqlite3.Error,KeyError):
        return {'status':'error','period_days':DAYS}
    coverage=('error' if failed else 'stale' if not 0 <= now-at <= 3600 else
              'partial' if pending or limited or skipped else 'scanned')
    unobserved = 0 if n and coverage=='scanned' else None
    j=rows.get('jev'); d=rows.get('discovery'); g=rows.get('google'); count=g[0] if g else 0
    return {'status':coverage if n or coverage != 'scanned' else 'no_journals','period_days':DAYS,'last_scan':at,'pending_files':pending,
            'meter_replay': 'google_meter_v1' not in meta or 'google_replay' in meta,
            'skipped_records':skipped,'jev_classifications':j[0] if j else unobserved,
            'jev_discovery_calls':d[0] if d else unobserved,
            'google_assistant_records':count if g or (n and coverage=='scanned') else None,
            'google_reported_tokens':{k:g[1+i] if g and g[6+i]==count else None for i,k in enumerate(TOKEN_FIELDS)}}


def daily_tokens(state, now):
    """Observed counts by pool and local date. Reading this never opens a journal."""
    try:
        path = _cache(state)
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=.2)) as db:
            last = db.execute("SELECT v FROM meta WHERE k='scanned_at'").fetchone()
            rows = (db.execute("SELECT * FROM daily WHERE day >= date(?,'unixepoch','localtime','-29 days')",(now,))
                    if last and int(last[0]) <= now else db.execute(DAILY_SQL,(now-HISTORY_DAYS*86400, now)))
            out = {}
            for route, day, tokens in rows:
                if route in POOLS and tokens:
                    bucket = out.setdefault(POOLS[route], {})
                    bucket[day] = bucket.get(day, 0) + tokens
            return out
    except (OSError,ValueError,sqlite3.Error):
        return {}


def google_meter(state, now):
    """Read grouped Google receipts on refresh only. Old schemas still report unpriced usage."""
    scan = summary(state, now=now)
    try:
        path = _cache(state)
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=.2)) as db:
            if any(row[1] == 'usd' for row in db.execute('PRAGMA table_info(event)')):
                details = 'model,credential_id,sum(usd),count(usd),max(CASE WHEN live=1 AND usd>0 THEN t END)'
            else:
                details = 'NULL,NULL,NULL,0,NULL'
            rows = db.execute(f'''SELECT date(t,'unixepoch','localtime'), {details}, count(*),
                sum(coalesce(nullif(e,0),coalesce(a,0)+coalesce(b,0)+coalesce(c,0)+coalesce(d,0)))
                FROM event WHERE route='google' AND t>? AND t<=? GROUP BY 1,2,3''',
                              (now-HISTORY_DAYS*86400, now)).fetchall()
    except (OSError, ValueError, sqlite3.Error):
        rows = []
    return scan, rows


def attach_tokens(rows, state, now, claude_roots):
    """Project the private cache into presentation rows; never change a quota or spend figure."""
    if not state:
        return
    by_pool = daily_tokens(state, now.timestamp())
    today = now.astimezone().date()
    dates = [(today-dt.timedelta(days=i)).isoformat() for i in reversed(range(HISTORY_DAYS))]
    # A bridge with its own Claude config can still symlink projects to the native home.
    bridge = (Path.home()/'.pi'/'claude-bridge-home'/'projects').resolve()
    for row in rows:
        pool = row['pool']
        pi = by_pool.get(pool)
        api = row.get('api') or {}
        if api.get('includes_pi_tokens'):
            reconciled = {r['date']: r['tokens'] for r in api.get('days', []) if type(r.get('tokens')) is int}
            # Prefer the same reconciled bucket the API tab shows. For dates outside
            # the saved API series, Pi alone is still useful as an observation.
            days = [reconciled.get(day, (pi or {}).get(day, 0)) for day in dates]
            row['tokens'] = {'today': days[-1], 'days': days, 'observed': True}
            continue
        if not pi or row.get('reading_origin') == 'mac':
            continue  # adopted numbers can already include these same journals
        native = {r['day']:r['tokens'] for r in (row.get('usage_cost') or {}).get('daily', [])
                  if isinstance(r,dict) and isinstance(r.get('day'),str) and type(r.get('tokens')) is int}
        for r in api.get('days', []):
            if isinstance(r,dict) and isinstance(r.get('date'),str) and type(r.get('tokens')) is int:
                native[r['date']] = r['tokens']
        shared = pool == 'claude' and bridge in claude_roots
        # The local API run ledger records --no-session workers (not Pi journals).
        # Provider-wide API readings, however, may already contain the journaled requests.
        overlaps = shared or (bool(api) and api.get('days_source', api.get('source')) != 'local-meter')
        days = [(max if overlaps else sum)((native.get(day,0), pi.get(day,0))) for day in dates]
        row['tokens'] = {'today': days[-1], 'days': days, 'observed': True}


def hourly_by_pool(state, now=None):
    """Per-pool local Pi tokens and reported USD grouped by UTC epoch-hour."""
    if not state:
        return {}
    now_ts = int(time.time() if now is None else now)
    since = now_ts - HISTORY_DAYS * 86400
    try:
        path = _cache(state)
        if not path.is_file():
            return {}
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=.1)) as db:
            cols = {r[1] for r in db.execute('PRAGMA table_info(event)')}
            usd_col = 'sum(coalesce(usd, 0.0)), sum(CASE WHEN usd IS NOT NULL AND usd > 0 THEN 1 ELSE 0 END)' if 'usd' in cols else '0.0, 0'
            rows = db.execute(
                f'''SELECT route, (t / 3600) AS hr,
                    sum(coalesce(nullif(e,0), coalesce(a,0)+coalesce(b,0)+coalesce(c,0)+coalesce(d,0))),
                    {usd_col}
                    FROM event WHERE t > ? AND t <= ? AND route NOT IN ('jev', 'discovery')
                    GROUP BY 1, 2''',
                (since, now_ts),
            ).fetchall()
    except (OSError, ValueError, sqlite3.Error):
        return {}
    out = {}
    for route, hr, tokens, usd, priced_n in rows:
        pool = POOLS.get(route)
        if not pool or hr is None:
            continue
        bucket = out.setdefault(pool, {})
        prev_tok, prev_usd, prev_priced = bucket.get(int(hr), (0, 0.0, False))
        bucket[int(hr)] = (
            prev_tok + int(tokens or 0),
            round(prev_usd + float(usd or 0.0), 6),
            bool(prev_priced or (priced_n or 0) > 0),
        )
    return out


def default_root():
    return Path(os.environ.get('PI_CODING_AGENT_DIR') or Path.home()/'.pi'/'agent')/'sessions'


def automatic(state, enabled):
    """Enable only a root already explicitly read by this installation. No path is saved."""
    path = _cache(state)
    with closing(sqlite3.connect(path,timeout=1)) as db, db:
        if enabled:
            root=default_root()
            info=root.lstat()
            meta=dict(db.execute("SELECT k,v FROM meta WHERE k IN ('root','root_path')"))
            pathkey = _digest(str(root.resolve(strict=True)))
            if meta.get('root') != _digest(info.st_dev,info.st_ino) or meta.get('root_path',pathkey) != pathkey:
                raise ValueError('First scan your active Pi sessions directory using --sessions')
            db.execute("INSERT OR REPLACE INTO meta VALUES ('root_path',?)",(pathkey,))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('automatic',?)",(str(int(enabled)),))


def refresh_if_enabled(state, now=None):
    """Called only on explicit/dashboard refresh paths, never to render a Glance or web page."""
    now=int(time.time() if now is None else now)
    try:
        path=_cache(state)
        db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.1)
        try:
            meta=dict(db.execute("SELECT k,v FROM meta WHERE k IN ('automatic','root','scanned_at','pending','google_meter_v1')"))
        finally: db.close()
        if meta.get('automatic') != '1':
            return False
        upgrading = 'google_meter_v1' not in meta
        if not upgrading and now - int(meta['scanned_at']) < (60 if int(meta['pending']) else 300):
            return False
        refresh(default_root(),state,now=now,budget=8 << 20,file_limit=16)
        return upgrading
    except (OSError,ValueError,KeyError,sqlite3.Error):
        _record_failure(state)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--sessions',type=Path,help='Read one bounded batch from this Pi sessions directory')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--enable-auto',action='store_true',help='Opt in to incremental reads of the active Pi journals')
    group.add_argument('--disable-auto',action='store_true',help='Stop automatic reading; retain the private cache')
    opts=parser.parse_args()
    result=refresh(opts.sessions,opts.state) if opts.sessions else summary(opts.state)
    if opts.enable_auto or opts.disable_auto: automatic(opts.state,opts.enable_auto)
    print(json.dumps(result))
