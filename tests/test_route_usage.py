#!/usr/bin/env python3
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

if __name__ == '__main__':
    unittest.main()
