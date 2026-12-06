"""One read-only accounting contract across Pi receipts, the meter and Glance."""
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts import api_usage, fleetctl, mac_readings, pi_observations as pi, usage_page

POOL = 'gemini-metered'
DAY = dt.datetime.fromtimestamp(1796558400).replace(hour=12, minute=0, second=0, microsecond=0).astimezone()


class GeminiMeter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'state'
        self.state.mkdir()
        self.root = Path(tmp.name) / 'sessions'
        self.root.mkdir()
        self.journal = self.root / 'one.jsonl'
        self.now = DAY
        self.roster = {'quota_pools': {POOL: {}}}

    def receipt(self, id, usd, tokens=17, *, key=None, at=None, **extra):
        usage = {'input': tokens, 'totalTokens': tokens}
        if usd != 'missing':
            usage['cost'] = usd if isinstance(usd, dict) else {'total': usd}
        return {'type': 'message', 'timestamp': (at or self.now - dt.timedelta(seconds=5)).isoformat(),
                'message': {'role': 'assistant', 'provider': 'google', 'api': 'google-generative-ai',
                            'model': 'gemini-4-neon', 'responseId': str(id), 'usage': usage,
                            'credential_id': key, 'content': 'private-prompt-fixture', **extra}}

    def append(self, *receipts, path=None):
        with (path or self.journal).open('a') as f:
            for receipt in receipts:
                f.write(json.dumps(receipt) + '\n')

    def scan(self, **kw):
        return pi.refresh(self.root, self.state, now=self.now.timestamp(), **kw)

    def legacy_schema(self):
        with closing(sqlite3.connect(pi._cache(self.state))) as db, db:
            for col in ('model', 'usd', 'credential_id', 'live'):
                db.execute(f'ALTER TABLE event DROP COLUMN {col}')
            db.execute("DELETE FROM meta WHERE k='google_meter_v1'")

    def meter(self):
        with patch.object(api_usage, '_get_json', side_effect=AssertionError('unexpected network request')):
            return api_usage.refresh(self.state, self.roster, {}, now=self.now, force=True)[POOL]

    def project(self):
        pool = {'pool': POOL, 'name': 'Gemini API', 'level': 'off'}
        api_usage.attach([pool], self.state, now=self.now)
        pi.attach_tokens([pool], self.state, self.now, [])
        mac_readings.attach_shared_tokens([pool], self.state, self.now)
        return pool

    def test_dec6_totals_upgrade_immediately_once_and_agree_on_both_token_surfaces(self):
        receipts = [self.receipt(i, .1, 250_000) for i in range(274)]
        receipts.append(self.receipt(274, 9.3988532, 448_115))
        self.append(*receipts, self.receipt('aborted', 0, tokens=0),
                    self.receipt('vertex', 30, api='google-vertex'),
                    self.receipt('subscription', 30, provider='antigravity'))
        self.append(receipts[42], path=self.root / 'copy.jsonl')
        self.scan()
        self.legacy_schema()
        old = self.meter()
        self.assertIsNone(old['spend']['today_usd'])
        self.assertEqual(old['spend']['today_unpriced'], 275)
        self.assertGreater(self.scan()['bytes_read'], 0)
        meter = self.meter()
        self.assertAlmostEqual(meter['spend']['today_usd'], 36.7988532)
        self.assertEqual(meter['spend']['today_usd'], meter['spend']['week_usd'])
        self.assertEqual(meter['spend']['today_usd'], meter['spend']['month_usd'])
        self.assertEqual(meter['source_label'], 'Estimated from Pi + Crossfeed logs')
        today = meter['days'][-1]
        self.assertEqual((today['pi_responses'], today['tokens']), (275, 68_948_115))
        self.assertEqual(meter['top_models'][0]['model'], 'gemini-4-neon')
        self.assertEqual(self.project()['tokens']['today'], today['tokens'])
        self.assertEqual(mac_readings._pool_tokens(self.state, self.roster, self.now)[POOL]['today'], today['tokens'])
        (self.state / mac_readings.CONFIG).write_text(json.dumps({'url': 'https://example.test/'}))
        (self.state / mac_readings.CACHE).write_text(json.dumps({'snapshots': {}, 'token_day': today['date'],
              'observed_tokens': {POOL: {'today': 123, 'observed': True, 'days': [123]}}}))
        self.assertEqual(self.project()['tokens']['today'], today['tokens'])
        self.assertEqual(self.scan()['bytes_read'], 0)
        self.assertEqual(self.meter()['days'][-1], today)
        notice, = fleetctl.api_spend_notices([self.project()], self.now)
        self.assertEqual(notice['kind'], 'api_spend')
        self.assertIn('$36.80 est. today', notice['text'])
        self.assertNotIn('at', notice)  # historical replay never generates a system popup

    def test_keys_coverage_crossfeed_runs_and_media_remain_distinct(self):
        raw_key = 'AIza' + 'fictional-private-fixture-value'
        ref = 'op://private-fixture/reference'
        self.roster['quota_pools'][POOL]['api_keys'] = {'abcd': 'Pi coding', 'a123': 'Media',
                                                        'zzzz': ref, 'zzzy': raw_key, raw_key: 'Rejected'}
        self.append(self.receipt('a', 1, key='abcd', api_key=raw_key),
                    self.receipt('b', {'total': 0, 'priced': True}, key='a123'),
                    self.receipt('c', {'total': 0, 'input': 0, 'output': 0}, key=raw_key, model=ref),
                    self.receipt('d', float('inf'), model=raw_key))
        self.scan()
        (self.state / 'runs.jsonl').write_text(json.dumps({'quota_pool': POOL, 'ended_at': self.now.isoformat(),
                 'cost': {'estimated_usd': 0.25}, 'tokens': {'total': 5}}) + '\n')
        (self.state / 'gemini-media-spend.json').write_text(json.dumps({'days': {self.now.date().isoformat(): [
            {'status': 'completed', 'actual_usd': 0.5, 'credential_id': 'a123'}, {'status': 'reserved', 'actual_usd': 2}]}}))
        meter = self.meter()
        today = meter['days'][-1]
        self.assertEqual((today['requests'], today['pi_responses'], today['media_calls'], today['unpriced']), (6, 4, 1, 2))
        self.assertEqual(today['tokens'], 73)
        self.assertEqual(self.project()['tokens']['today'], 73)
        self.assertEqual([k['name'] for k in meter['keys']], ['Pi coding', 'Media', 'Unattributed'])
        for period in ('today', 'week', 'month'):
            for field in ('usd', 'unpriced'):
                key = f'{period}_{field}'
                self.assertEqual(sum(row['spend'].get(key) or 0 for row in meter['keys']), meter['spend'][key])
        for field in ('requests', 'tokens'):
            self.assertEqual(sum(row[field] for row in meter['keys']), today[field])
        for secretish in (raw_key, ref, 'private-prompt-fixture'):
            self.assertNotIn(secretish, json.dumps(self.project()))
            self.assertNotIn(secretish.encode(), pi._cache(self.state).read_bytes())
        html = usage_page.metered_api_table([self.project(), {'pool': 'antigravity-gemini', 'usage_cost': {'today_usd': 999}}])
        self.assertIn('≥ $1.75 est.', html)
        self.assertIn('id="gemini-metered"', html)
        self.assertNotIn('999', html)

    def test_bounded_replay_does_not_reset_live_cursor_or_alert_for_a_duplicate(self):
        older = self.root / 'older.jsonl'
        self.append(self.receipt('first', 1), self.receipt('old-second', .25), path=older)
        self.append(self.receipt('other', .5))
        self.scan()
        self.legacy_schema()
        self.now += dt.timedelta(minutes=1)
        scan = self.scan(budget=1, file_limit=1)
        self.assertTrue(scan['meter_replay'])
        self.assertGreater(scan['pending_files'], 0)
        self.assertEqual(scan['status'], 'partial')
        self.now += dt.timedelta(minutes=1)
        fresh = self.receipt('fresh', .75)
        self.append(fresh, fresh)
        self.scan(budget=1, file_limit=1)  # one live receipt, before any more legacy replay
        reading = self.meter()
        self.assertIn('external_seen_at', reading)
        notice, = fleetctl.api_spend_notices([self.project()], self.now)
        self.assertIn('at', notice)
        moved = self.project()
        moved['level'] = 'normal'
        self.assertEqual(fleetctl.api_spend_notices([moved], self.now), [])
        moved.update(level='off', level_control={'when': self.now.isoformat()})
        self.assertNotIn('at', fleetctl.api_spend_notices([moved], self.now)[0])
        self.assertEqual(self.scan()['google_assistant_records'], 4)
        self.assertAlmostEqual(self.meter()['spend']['today_usd'], 2.50)
        self.now += dt.timedelta(hours=2)
        self.assertEqual(self.project()['api']['pi_scan']['status'], 'stale')
        self.assertNotIn('at', fleetctl.api_spend_notices([self.project()], self.now)[0])

    def test_true_zero_and_local_midnight_are_not_missing_or_unpriced(self):
        midnight = self.now.replace(hour=0, minute=0, second=0)
        self.append(self.receipt('before', 1.5, at=midnight - dt.timedelta(seconds=1)),
                    self.receipt('zero', {'total': 0, 'priced': True}, at=midnight))
        self.scan()
        block = self.meter()
        self.assertEqual(block['spend']['today_usd'], 0)
        self.assertEqual(block['spend']['week_usd'], 1.5)
        self.assertNotIn('today_unpriced', block['spend'])
        self.assertEqual(self.project()['tokens']['today'], 17)
        self.now += dt.timedelta(days=1)
        self.assertIsNone(self.project()['api']['spend']['today_usd'])
        self.assertEqual(self.project()['tokens']['today'], 0)
