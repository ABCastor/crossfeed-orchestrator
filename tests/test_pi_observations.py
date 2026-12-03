"""Offline Pi receipts are observations, never a count of dispatched jobs or a spend reading."""
import datetime as dt
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import pi_observations as p


class PiObservations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/'sessions'
        self.state = Path(temp.name)/'state'
        self.project = self.root/'private-project-needle'
        self.project.mkdir(parents=True)
        self.a = self.project/'thread.jsonl'
        self.now = int(time.time())
        self.t = dt.datetime.fromtimestamp(self.now-2,dt.timezone.utc).isoformat()

    def rec(self, role, **kw):
        return {'type':'message','timestamp':self.t,'id':'private-response-id',
                'message':dict(role=role,content='private-prompt-needle',**kw)}

    def jev(self):
        return self.rec('toolResult',toolName='codemode',details={'calls':[dict(status='ok',name='models.classify',
                           id='private-call-id',args='typesafe/jev-latest')]})

    def google(self):
        return self.rec('assistant',provider='google',api='google-generative-ai',usage={'input':31,'output':7})

    def append(self, path, *rows):
        with path.open('ab') as out:
            for row in rows:
                out.write(json.dumps(row).encode()+b'\n')

    def scan(self, **kw):
        return p.refresh(self.root,self.state,now=self.now,**kw)

    def test_pool_receipts_copies_native_overlap_and_disjoint_api(self):
        day = dt.datetime.fromtimestamp(self.now-2).date().isoformat()
        for provider in [*p.POOLS, 'typesafe']:
            row = self.rec('assistant', provider=provider, api='google-generative-ai',
                           usage={'input':10, 'output':5, 'cacheRead':7, 'cacheWrite':2},
                           responseId='same-id-on-unrelated-providers')
            self.append(self.a,row)
            self.append(self.project/'fork.jsonl',dict(row,id='new-fork-id'))
        self.scan()
        daily = p.daily_tokens(self.state,self.now)
        self.assertEqual(set(daily),set(p.POOLS.values()))
        self.assertEqual(daily['codex'][day],24)
        self.assertEqual(daily['gemini-metered'][day],24)
        now = dt.datetime.fromtimestamp(self.now, dt.timezone.utc)
        cost = {'daily':[{'day':day,'tokens':19,'usd':2.5}]}
        api = {'source':'local-meter','days':[{'date':day,'tokens':9,'usd':1.5,'requests':2}]}
        rows = [dict(pool='claude',usage_cost=cost),dict(pool='codex',usage_cost=cost),
                dict(pool='gemini-metered',api=api),dict(pool='openrouter-free',api=dict(api,source='provider')),
                dict(pool='opencode-go',reading_origin='mac',tokens={'today':91,'days':[91]})]
        with patch.object(p,'_inventory',side_effect=AssertionError('render scanned journals')):
            p.attach_tokens(rows,self.state,now,[(Path.home()/'.pi/claude-bridge-home/projects').resolve()])
        self.assertEqual([r['tokens']['today'] for r in rows],[24,43,33,24,91])
        self.assertEqual(len(rows[0]['tokens']['days']),30)
        self.assertEqual((cost['daily'][0]['usd'],api['days'][0]['requests']), (2.5,2))
        p.attach_tokens(rows,self.state,now,[])
        self.assertEqual(rows[0]['tokens']['today'],43)

    def test_migration_replays_old_cursor_without_recounting_or_enabling(self):
        import sqlite3
        self.append(self.a,self.google(),self.rec('assistant',provider='openai',usage={'totalTokens':98}))
        self.scan()
        with sqlite3.connect(p._cache(self.state)) as db:
            db.execute("DELETE FROM meta WHERE k='pool_tokens_v1'")
            db.execute("DELETE FROM event WHERE route='openai'")
        self.assertGreater(self.scan()['bytes_read'],0)
        self.assertEqual(sum(p.daily_tokens(self.state,self.now)['codex'].values()),98)
        self.assertEqual(p.summary(self.state)['google_assistant_records'],1)
        self.assertEqual(self.scan()['bytes_read'],0)

    def test_usage_table_does_not_count_observations_as_jobs(self):
        from scripts import usage_page
        self.append(self.a,self.jev(),self.google())
        view=usage_page.route_table({'rows':[],'pi_observations':self.scan()})
        self.assertIn('Jev · successful classifications</th><td>1',view)
        self.assertIn('Google API · assistant responses with usage</th><td>1',view)
        self.assertIn('Google API · reported total tokens</th><td>Unknown',view)
        self.assertNotIn('Jobs by route',view)
        self.assertEqual(usage_page.route_table({'rows':[]}),'')

    def test_explicit_sources_and_no_claim_of_money(self):
        self.assertEqual(p.summary(self.state)['status'],'not_read')
        self.assertIsNone(self.scan()['jev_classifications'])
        a=self.jev(); a['message']['details']['calls'].append(dict(a['message']['details']['calls'][0],id='failed',status='error'))
        b=self.google(); c=self.google(); c['message']['provider']='openrouter'; d=self.google();d['message']['usage']={'output':0}
        self.append(self.a,a,b,c,d)
        v=self.scan()
        self.assertEqual((v['status'],v['jev_classifications'],v['google_assistant_records']),('scanned',1,1))
        self.assertEqual(v['google_reported_tokens'],dict(input=31,output=7,totalTokens=None,cacheRead=None,cacheWrite=None))
        self.assertNotIn('cost',v); self.assertNotIn('balance',v)
        content=(self.state/'pi-observations/activity.sqlite3').read_bytes()+json.dumps(v).encode()
        for private in (b'private-response-id',b'private-call-id',b'private-project-needle',b'private-prompt-needle'):
            self.assertNotIn(private,content)
        aged=p.summary(self.state,now=self.now+8*86400)
        self.assertEqual(aged['status'],'stale')
        self.assertIsNone(aged['google_assistant_records'])

    def test_copies_append_and_repeated_scan(self):
        self.append(self.a,self.jev(),self.google())
        self.scan()
        self.assertEqual(self.scan()['bytes_read'],0)
        (self.project/'copy.jsonl').write_bytes(self.a.read_bytes())
        v=self.scan()
        self.assertEqual((v['google_assistant_records'],v['jev_classifications']),(1,1))
        # Two different turns, with one missing output counter, don't make a known combined output.
        g=self.google();g['id']='other';g['message']['usage']={'input':5}
        self.append(self.a,g); v=self.scan()
        self.assertEqual((v['google_assistant_records'],v['google_reported_tokens']['input']),(2,36))
        self.assertIsNone(v['google_reported_tokens']['output'])

    def test_jev_discovery_receipts_not_candidate_or_fallback_counts(self):
        def lookup(tool, key, candidates, fallback):
            return self.rec('toolResult',toolName=tool,toolCallId=key,isError=False,
                            details={'candidates':candidates,'fallbackUsed':fallback})
        one=lookup('jev_find_tools','lookup-one',['a','b'],False)
        two=lookup('jev_find_skill','lookup-two',['a'],False)
        bad=self.jev();bad['message']['toolName']='unrelated'
        self.append(self.a,one,one,two,lookup('jev_find_skill','none',[],False),
                    lookup('jev_find_tools','fallback',['a'],True),
                    lookup('jev_find_tools','malformed',['a'],None),bad)
        self.append(self.project/'branch.jsonl',two)
        v=self.scan()
        self.assertEqual(v['jev_discovery_calls'],2)
        self.assertEqual(v['jev_classifications'],0)
        from scripts import usage_page
        view=usage_page.route_table({'rows':[],'pi_observations':v})
        self.assertIn('Jev · successful discovery calls</th><td>2',view)

    def test_partial_and_rotation(self):
        raw=json.dumps(self.google()).encode()
        self.a.write_bytes(raw[:70]);v=self.scan()
        self.assertEqual(v['status'],'partial'); self.assertIsNone(v['google_assistant_records'])
        self.assertEqual(self.scan()['bytes_read'],0)
        with self.a.open('ab') as f:f.write(raw[70:]+b'\n')
        self.assertEqual(self.scan()['google_assistant_records'],1)
        self.a.write_bytes(b'');self.append(self.a,self.jev())
        v=self.scan();self.assertEqual((v['jev_classifications'],v['google_assistant_records']),(1,1))
        self.a.rename(self.project/'archive.jsonl');self.append(self.a,self.google())
        self.assertEqual(self.scan()['google_assistant_records'],1)

    def test_budget_eventual_progress_and_oversize_recovery(self):
        with patch.object(p,'MAX_LINE',512),patch.object(p,'SLICE',700):
            self.a.write_bytes(b'x'*2800+b'\n')
            self.append(self.a,self.jev())
            self.append(self.project/'other.jsonl',self.google())
            for i in range(10):
                v=self.scan(budget=600,file_limit=1)
                self.assertLessEqual(v['bytes_read'],1113)
                if v['pending_files']==0:break
            self.assertEqual((v['pending_files'],v['jev_classifications'],v['google_assistant_records']),(0,1,1))
            self.assertEqual(v['skipped_records'],1)
            self.assertEqual(v['status'],'partial')

    # BR-ROUTE-USAGE-003
    def test_recreated_root_replays_without_double_counting_or_new_opt_in(self):
        import sqlite3
        from contextlib import closing
        with patch.object(p,'default_root',return_value=self.root):
            self.append(self.a,self.google(),self.jev())
            self.scan(); p.automatic(self.state,True)
            old=self.root.rename(self.root.with_name('old'))
            self.project.mkdir(parents=True)
            self.append(self.a,self.google(),self.jev(),self.rec('assistant',provider='openai-codex',
                        responseId='new',usage={'totalTokens':15}))
            p.refresh_if_enabled(self.state,self.now+301)
            view=p.summary(self.state,now=self.now+301)
            self.assertEqual(view['last_scan'],self.now+301)
            self.assertEqual((view['google_assistant_records'],view['jev_classifications']),(1,1))
            self.assertEqual(sum(p.daily_tokens(self.state,self.now+301)['codex'].values()),15)
            with closing(sqlite3.connect(p._cache(self.state))) as db:
                self.assertEqual(db.execute('select count(*) from event').fetchone()[0],3)
                self.assertEqual(db.execute("select v from meta where k='automatic'").fetchone()[0],'1')
            with self.assertRaises(ValueError): p.refresh(old,self.state)

    # BR-ROUTE-USAGE-003
    def test_failed_reader_visible_with_last_observation_then_clears(self):
        from scripts import usage_page
        with patch.object(p,'default_root',return_value=self.root):
            self.append(self.a,self.google()); self.scan(); p.automatic(self.state,True)
            away=self.root.rename(self.root.with_name('away'))
            p.refresh_if_enabled(self.state,self.now+301)
            view=p.summary(self.state,now=self.now+301)
            self.assertEqual((view['status'],view['google_assistant_records']),('error',1))
            self.assertIn('Pi journal refresh failed',usage_page.pi_observed_table(view))
            away.rename(self.root); p.refresh_if_enabled(self.state,self.now+302)
            self.assertEqual(p.summary(self.state,now=self.now+302)['status'],'scanned')
            p._cache(self.state).write_bytes(b'broken database')
            view=p.summary(self.state,now=self.now+302)
            self.assertEqual(view['status'],'error')
            self.assertIn('Unknown',usage_page.pi_observed_table(view))

    def test_normal_reads_only_follow_an_explicitly_enabled_root(self):
        with patch.object(p,'default_root',return_value=self.root):
            self.append(self.a,self.google());p.refresh_if_enabled(self.state,self.now)
            self.assertEqual(p.summary(self.state)['status'],'not_read')
            self.scan();self.append(self.a,self.jev())
            p.refresh_if_enabled(self.state,self.now+301)
            self.assertEqual(p.summary(self.state)['jev_classifications'],0)
            p.automatic(self.state,True)
            with patch.object(p,'_inventory',side_effect=AssertionError('unexpected scan')):
                p.refresh_if_enabled(self.state,self.now+15)
                p.summary(self.state)
            p.refresh_if_enabled(self.state,self.now+301)
            self.assertEqual(p.summary(self.state,now=self.now+301)['jev_classifications'],1)
            p.automatic(self.state,False)
            with patch.object(p,'_inventory',side_effect=AssertionError('disabled')):
                p.refresh_if_enabled(self.state,self.now+700)

    # BR-ROUTE-USAGE-003
    def test_inode_only_cache_migrates_only_on_original_identity(self):
        import sqlite3
        from contextlib import closing
        self.append(self.a,self.google()); self.scan()
        with closing(sqlite3.connect(p._cache(self.state))) as db, db:
            db.execute("delete from meta where k='root_path'")
        old=self.root.rename(self.root.with_name('original'))
        self.root.mkdir()
        with self.assertRaises(ValueError): self.scan()
        self.root.rmdir(); old.rename(self.root)
        self.assertEqual(self.scan()['status'],'scanned')
        self.root.rename(self.root.with_name('again')); self.project.mkdir(parents=True)
        self.assertEqual(self.scan()['google_assistant_records'],1)

    # BR-ROUTE-USAGE-003
    def test_missing_and_different_source_never_become_zero(self):
        self.append(self.a,self.google());self.scan()
        other=self.root.parent/'other';other.mkdir()
        with self.assertRaises(ValueError):p.refresh(other,self.state)
        self.a.unlink();self.assertEqual(self.scan()['status'],'no_journals')
        # A known historical observation remains a fact, even after the journal disappears.
        self.assertEqual(p.summary(self.state)['google_assistant_records'],1)
