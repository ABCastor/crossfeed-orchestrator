"""End-to-end at the ledger, CLI and MCP boundaries; never exercise a real key."""
from contextlib import closing
import json
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
MODULE=ROOT/'modules/decide'
if not MODULE.exists(): raise unittest.SkipTest('optional decision source absent')
sys.path[:0]=[str(ROOT/'scripts'),str(MODULE)]
from crossfeed_decisions import engine, protocol, roster

class DecisionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/'calls.sqlite3'
        self.name='go:gemini-decision-1'
        self.policy={'enabled':True,'data_policy':'public-only'}
        self.cfg={'decisions':{'go_extra_usage_off':True,'lanes':{self.name:self.policy}}}
        self.req=dict(task='done',kind='choice',state={'crit':'test','report':'ok'},criteria={'PASS':'PASS','FAIL':'FAIL'},instructions='judge',data_class='public')
        self.reply={'model':'gemini-decision-1','answers':{'v':{'type':'choice','choice':'PASS'}},
                    'usage':{'cost':0,'input_tokens':100,'output_tokens':0,'opencode':{'billing_source':'go','list_cost':0.00001,'allowance':0.00006}}}
        p=patch.dict(os.environ,OPENCODE_API_KEY='fixture');p.start();self.addCleanup(p.stop)
    def run_req(self):
        return engine.run(self.req,overlay=self.cfg,path=self.db,send=lambda *a:self.reply)
    def rows(self):
        with closing(sqlite3.connect(self.db)) as db:return db.execute('SELECT status,cash,list_cost,allowance FROM calls').fetchall()

    # BR-DECIDE-001 / BR-DATA-001
    def test_quality_privacy_and_positive_control(self):
        for req in [dict(task='keep-going'),dict(data_class='private'),dict(lane='local:clef')]:
            with patch.dict(self.req,req),self.assertRaises(ValueError):self.run_req()
        self.assertFalse(self.db.exists())
        self.assertEqual(self.run_req()['answer'],'PASS')
        self.assertEqual(self.rows(),[('settled','0','0.00001','0.00006')])
    # BR-DECIDE-002
    def test_ambiguous_holds_cannot_overspend(self):
        self.cfg['decisions']['go_monthly_decision_usd']=3 # 10% cap: one 0.21 hold fits
        self.reply['usage'].pop('cost')
        with self.assertRaises(ValueError):self.run_req()
        with self.assertRaisesRegex(ValueError,'allowance cap'):self.run_req()
        self.assertEqual(self.rows(),[('pending',None,None,None)])
    # BR-DECIDE-002
    def test_extra_usage_freezes(self):
        self.reply['usage']['cost']=0.2
        with self.assertRaisesRegex(ValueError,'billing'):self.run_req()
        with self.assertRaisesRegex(ValueError,'reconciliation'):self.run_req()
        self.assertEqual(self.rows(),[('blocked','0.2',None,None)])
    def test_billed_invalid_answer(self):
        self.reply['answers']['v']['choice']='bad'
        with self.assertRaises(ValueError):self.run_req()
        self.assertEqual(self.rows()[0][0],'settled')
    def test_remote_parts_are_not_text(self):
        for state in [{'file': 'file-id'}, {'parts':[{'type':'image_url','image_url':{'url':'https://example.invalid'}}]}]:
            with self.assertRaises(ValueError):protocol.wire(dict(self.req,state=state))

    def test_question_and_output_types(self):
        for kind,c,a,val in [('score',['a','b'],{'type':'score','score':0.5},0.5),('bool',{'true':'t','false':'f'},{'type':'noul','noul':0.8},0.8)]:
            req=dict(self.req,kind=kind,criteria=c);self.assertEqual(protocol.wire(req)['questions']['v']['type'],a['type'])
            self.assertEqual(protocol.answer(req,{'answers':{'v':a}}),val)
        req=dict(self.req,kind='extract',fields={'amount':{'type':'number'}})
        self.assertIn('fields',protocol.wire(req))
        self.assertEqual(protocol.answer(req,{'answers':{'amount':{'type':'number','value':42}}}),{'amount':42})
        with self.assertRaises(ValueError):protocol.answer(req,{'answers':{}})
    # BR-CASH-003 / BR-DATA-001
    def test_paid_explicit_and_free_public_only(self):
        for name in ['typesafe:jev-1.14','openrouter:cloudflare/clef','free:perplexity/pplx-decider-v1.3:free']:
            cfg={'lanes':{name:{'enabled':True}},'evidence':{'test:choice':{name:[[2,3,2]]}}}
            req=dict(self.req,task='test',lane=name)
            self.assertEqual(roster.select(req,cfg)[0],name)
            with self.assertRaises(ValueError):roster.select(dict(req,data_class='private'),cfg)
            if not name.startswith('free'):
                with self.assertRaises(ValueError):roster.select(dict(req,lane=None),cfg)
            cfg['evidence']['test:choice'][name]=[[1,3,2]]
            with self.assertRaises(ValueError):roster.select(req,cfg)
    # BR-CASH-002 / BR-CASH-003
    def test_paid_extraction_checks_digest_and_settles_shared_envelope(self):
        name='openrouter:cloudflare/clairic'; model='cloudflare/clairic'; host='Cloudflare'
        r={'task':'invoice','kind':'extract','fields':{'name':{'type':'text'}},'state':{'text':'Name: Ada'},'data_class':'public','lane':name}
        body=dict(protocol.wire(r),model=model,provider={'only':[host],'allow_fallbacks':False,'max_price':{'prompt':0.1,'completion':0.0}})
        policy={'enabled':True,'provider':host,'account':'test','key_ref':'op://fixture/test/password',
                'tariff':{'input':0.1,'output':0,'context_tokens':65536,'max_input_bytes':2000,'max_output_tokens':1,
                          'source':'fixture','quoted_at':'2025-01-01T00:00:00Z','valid_until':'2099-01-01T00:00:00Z'},
                'approved_prompt_sha256':[hashlib.sha256(protocol.encode(body).encode()).hexdigest()]}
        cfg={'decisions':{'lanes':{name:policy},'evidence':{'invoice:extract':{name:[[4,4,4]]}}},
             'cash_accounts':{'test':{'per_call_usd':0.01,'daily_usd':0.01,'pilot_usd':0.01,'expires_at':'2099-01-01T00:00:00Z'}}}
        ledger=self.db.with_suffix('.json')
        ledger.write_text(json.dumps({'schema':engine.cash.SCHEMA,'accounts':{'test':{'calls':{}}}}));ledger.chmod(0o600)
        def transport(url, data=None, key=None):
            if data is None: return {'data':{'id':model,'endpoints':[{'provider_name':host,'context_length':65536,'pricing':{'prompt':'0.0000001','completion':0}}]}}
            self.assertEqual(data,protocol.encode(body));self.assertTrue(url.endswith('/extractions'))
            return {'model':model,'provider':host,'answers':{'name':{'type':'text','value':'Ada'}},'usage':{'cost':0.004}}
        with patch.object(engine.cash,'ledger_path',return_value=ledger),patch.object(engine,'op_key',return_value='fixture'):
            def call(request): return engine.run(request,overlay=cfg,path=self.db,send=transport)
            with self.assertRaisesRegex(ValueError,'not owner-approved'):call(dict(r,state={'text':'not approved'}))
            self.assertEqual(call(r)['answer'],{'name':'Ada'})
            with self.assertRaisesRegex(ValueError,'cap'):call(r)
        actual=json.loads(ledger.read_text())['accounts']['test']['calls']
        self.assertEqual([x['cost_usd'] for x in actual.values()],['0.004'])

    # BR-CASH-005
    def test_nonzero_free_receipt_freezes_and_records_charge(self):
        model=roster.FREE[0];name='free:'+model
        cfg={'decisions':{'lanes':{name:{'enabled':True}},'evidence':{'test:choice':{name:[[2,2,2]]}}}}
        def transport(url,data=None,key=None):
            if data is None:return {'data':{'id':model,'endpoints':[{'provider_name':'Perplexity','context_length':262144,'pricing':{'prompt':0,'completion':0}}]}}
            return {'model':model,'provider':'Perplexity','usage':{'cost':0.001}}
        with patch.object(engine.cash,'ledger_path',return_value=self.db.with_suffix('.json')),patch.dict(os.environ,OPENROUTER_API_KEY='fixture'):
            def call():return engine.run(dict(self.req,task='test'),overlay=cfg,path=self.db,send=transport)
            with self.assertRaisesRegex(ValueError,'billing'):call()
            with self.assertRaisesRegex(ValueError,'frozen'):call()
        self.assertEqual(self.rows(),[('blocked','0.001',None,None)])

    # BR-DECIDE-001
    def test_optional_cli_and_stdio_eof(self):
        cmd=[sys.executable,str(ROOT/'scripts/crossfeed_cli.py'),'decide']
        env={**os.environ,'PYTHONPATH':''}
        no=subprocess.run(cmd+['--roster'],env=env,capture_output=True,text=True)
        self.assertEqual(no.returncode,3);self.assertIn('not installed',no.stderr)
        env['PYTHONPATH']=str(MODULE)
        proc=subprocess.run(cmd+['--roster'],env=env,capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(proc.stdout),json.loads(json.dumps(roster.LANES)))
        lines=[{'jsonrpc':'2.0','id':1,'method':'initialize'},{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':2,'method':'tools/list'}]
        proc=subprocess.run(cmd+['--mcp'],env=env,input=''.join(json.dumps(q)+'\n' for q in lines),capture_output=True,text=True,timeout=4,check=True)
        first,last=map(json.loads,proc.stdout.splitlines());self.assertIn('tools',first['result']['capabilities'])
        self.assertEqual(last['result']['tools'][0]['name'],'decide')
