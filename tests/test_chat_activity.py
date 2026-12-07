import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from scripts import chat_activity


class ChatActivity(unittest.TestCase):
    def test_counts_only_distinct_observed_chats_and_preserves_unknown(self):
        now = dt.datetime.now().astimezone()
        roster = {'chatgpt_gateway': {'lane_template': {'transport': {'api_base':'http://localhost:4319/v1'}}}}
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            self.assertIsNone(chat_activity.view({},now,root))
            self.assertEqual(chat_activity.view(roster,now,root), {'gpt':None,'gemini':None})
            (root/'studio').mkdir()
            stamp = now.isoformat(); drive = 'drive:abcdefghijk'
            (root/'studio/studio-ledger.json').write_text(json.dumps({'sources':{drive:{'requests':{'a':{'at':stamp},'b':{'at':stamp}}},'file:ignored':{'requests':{'c':{'at':stamp}}}},'issued':{'unsent':stamp},'finalSeen':{drive:stamp,'drive:anotherfinal01':stamp}}))
            self.assertEqual(chat_activity.view(roster,now,root)['gemini'], {'today':2,'seven_days':2})
            (root/'chat-starts.json').write_text(json.dumps({'version':1,'since':int(now.timestamp()*1000),'days':{now.date().isoformat():3, (now.date()-dt.timedelta(days=7)).isoformat():8}}))
            rows=chat_activity.view(roster,now,root)
            self.assertEqual((rows['gpt']['today'],rows['gpt']['seven_days']),(3,3))
            (root/'studio/studio-ledger.json').write_text('broken')
            self.assertIsNone(chat_activity.view(roster,now,root)['gemini'])
            self.assertEqual(chat_activity.view(roster,now,root)['gpt']['today'],3)
