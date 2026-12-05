#!/usr/bin/env python3
import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import route_usage
import usage_page


class Routes(unittest.TestCase):
    def test_subscription_only_does_not_read_an_unrelated_local_gateway(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            file = base/'receipts.json'
            file.write_text('{"version":1,"receipts":[{"request":"x","label":"unrelated","finish_at":1000,"outcome":"completed"}]}')
            self.assertEqual([], route_usage.project({'lanes':[]}, base, 2, file)['rows'])

    def test_gateway_owns_chat_and_unknown_is_not_zero(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            roster = {'lanes': [{'harness':'chatgpt-chat','selector':'chatgpt:pro','worker_label':'pro'},
                                {'harness':'chatgpt-chat','selector':'chatgpt:instant','worker_label':'instant'}]}
            worker = dict(run_id='x', ended_at='2024-01-01T00:00:00Z', identity_source='provider', actual_model='native', status='ok')
            (base/'runs.jsonl').write_text('\n'.join(json.dumps(dict(worker, harness=h)) for h in ('codex','codex','chatgpt-chat')))
            chat = base/'receipts.json'
            now = 1704067201
            def rows():
                return {r['selector']: r for r in route_usage.project(roster, base, now, chat)['rows']}
            self.assertIsNone(rows()['chatgpt:pro']['jobs'])
            r = dict(request='1', label='pro', finish_at=(now-1)*1000, outcome='completed')
            chat.write_text(json.dumps({'version':1, 'receipts':[r,r,dict(r,request='2',outcome='rate_limited'),
                dict(r,request='3',finish_at=None),dict(r,request='4',finish_at=(now-9*86400)*1000)]}))
            totals = rows()
            self.assertEqual((2,1,1,None),tuple(totals['chatgpt:pro'][k] for k in ('jobs','completed','refused','observed_model')))
            self.assertEqual(0,totals['chatgpt:instant']['jobs'])
            self.assertEqual((1,'native'),(totals['codex']['jobs'],totals['codex']['observed_model']))
            self.assertIn('Jobs by route',usage_page.route_table({'rows':list(totals.values())}))

class ChatStartsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.receipts = self.state / 'receipts.json'
        self.now = int(dt.datetime(2025, 1, 15, 12).timestamp())
        self.roster = {'lanes': [self.lane('reasoner', 'GPT-6', 'pro'), self.lane('legacy-name', 'Latest', 'pro'),
                                 self.lane('high', 'GPT-6', 'high'), self.lane('old-pro', 'GPT-5.6', 'pro'),
                                 self.lane('elsewhere', 'GPT-6', 'pro', 'another-account')]}

    @staticmethod
    def lane(label, row, level, pool='chatgpt-work'):
        return {'worker_label': label, 'worker_row': row, 'worker_level': level,
                'selector': 'chatgpt:' + label, 'harness': 'chatgpt-chat', 'quota_pool': pool}

    def receipt(self, request, label, ago, **fields):
        return dict({'request': request, 'label': label, 'claim_at': (self.now - ago) * 1000,
                     'finish_at': self.now * 1000, 'outcome': 'completed'}, **fields)

    def project(self):
        return route_usage.project(self.roster, self.state, self.now, self.receipts, include_chat_starts=True)

    # BR-CHAT-USAGE-001
    def test_chat_starts_are_deduplicated_and_use_claim_time_and_only_gpt6_pro_routes(self):
        week = 7 * 86400
        rows = [self.receipt('a', 'reasoner', 12), self.receipt('a', 'reasoner', 12),
                self.receipt('b', 'legacy-name', week - 1, finish_at=None, outcome='claimed'),
                self.receipt('c', 'reasoner', week), self.receipt('d', 'high', 5),
                self.receipt('e', 'old-pro', 2 * 86400), self.receipt('f', 'elsewhere', 1),
                self.receipt('g', 'reasoner', -1), self.receipt('h', 'reasoner', 30, claim_at=None),
                self.receipt('i', 'unknown', 40), self.receipt('j', 'reasoner', 14 * 86400)]
        self.receipts.write_text(json.dumps({'version': 1, 'receipts': rows}))
        (self.state / 'runs.jsonl').write_text(json.dumps({'harness': 'chatgpt-chat', 'quota_pool': 'chatgpt-work'}))
        result = self.project()
        counts, pro = result['chat_starts']
        self.assertEqual(pro, 2)
        self.assertEqual((counts['today'], counts['last_7d'], counts['day']), (2, 4, '2025-01-15'))
        self.assertEqual(counts['days'], [0] * 6 + [2, 0, 0, 0, 0, 1, 0, 2])
        self.assertEqual(next(r['jobs'] for r in result['rows'] if r['selector'] == 'chatgpt:legacy-name'), 0)

    # BR-CHAT-USAGE-001
    def test_zero_without_jobs_but_unreadable_is_not_an_authoritative_zero(self):
        for create_receipts in (False, True):
            if create_receipts:
                self.receipts.write_text(json.dumps({'version': 1, 'receipts': []}))
            counts, pro = self.project()['chat_starts']
            self.assertEqual((counts['today'], counts['last_7d'], counts['days'], pro), (0, 0, [0] * 14, 0))
        self.receipts.write_text('{')
        self.assertNotIn('chat_starts', self.project())


if __name__ == '__main__':
    unittest.main()
