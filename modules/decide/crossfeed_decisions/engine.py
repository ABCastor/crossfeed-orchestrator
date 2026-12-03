"""One attempt, fixed destinations, no redirects/proxies/retries. Ledger contains no task text."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import os
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit

import openrouter_budget as cash
from data_policy import paid_refusal
from .protocol import answer, encode, require, wire
from .roster import select

URLS = {'go':'https://opencode.ai/inference/go/systemone/v1/systemone',
        'typesafe':'https://api.typesafe.ai/v1/systemone',
        'free':'https://openrouter.ai/api/alpha/decisions',
        'openrouter':'https://openrouter.ai/api/alpha/decisions'}


def http(url, body=None, key=None):
    url=urlsplit(url)
    headers={'User-Agent':'Crossfeed/decision', 'Content-Type':'application/json'}
    if key:
        headers['Authorization']='Bearer '+key
    with closing(HTTPSConnection(url.hostname,timeout=25)) as conn:
        conn.request('POST' if body is not None else 'GET',url.path,body=body.encode() if body is not None else None,headers=headers)
        res=conn.getresponse()
        require(res.status==200, f'provider HTTP {res.status}; no retry')
        data=res.read(2_000_001)
        require(len(data)<=2_000_000,'provider response too large')
        return json.loads(data)


def config():
    return cash.owner_overlay(cash.owner_home()/'.config/orchestrator/access-overlay.json')


def db_path():
    return cash.ledger_path().with_name('decisions.sqlite3')


def op_key(ref):
    require(isinstance(ref,str) and ref.startswith('op://'), 'owner key reference required')
    p=subprocess.run(['op','read',ref],capture_output=True,timeout=15,check=False)
    require(p.returncode==0 and p.stdout.strip(),'key resolution failed')
    return p.stdout.decode().strip()


# BR-CASH-002 / BR-CASH-003 / BR-CASH-005
def router_quote(model, host, get):
    entry=get('https://openrouter.ai/api/v1/models/'+model+'/endpoints')['data']
    require(entry['id']==model,'catalog model mismatch')
    endpoints=[e for e in entry['endpoints'] if e.get('provider_name')==host]
    require(bool(endpoints),'pinned host not listed')
    rates=[]
    for e in endpoints:
        p=e['pricing']; rate=cash.dollars(p['prompt'])*1_000_000
        require(all(cash.dollars(v)==0 for k,v in p.items() if k not in ('prompt','discount')), 'unsupported non-input price')
        rates.append((rate,cash.positive_integer(e['context_length'])))
    return max(r for r,_ in rates),max(n for _,n in rates)


# BR-DECIDE-002: reserve full context; include every unresolved call across windows.
def reserve(db, name, model, route, cfg):
    db.execute('BEGIN IMMEDIATE')
    now=time.time()
    if route=='go':
        require(cfg.get('go_extra_usage_off') is True,'owner must confirm Go Extra Usage off')
        percent=cash.dollars(cfg.get('go_percent',10)); require(percent<=100,'percent out of range')
        # Compare list USD to the plan's decision-only monthly limit (base Go: $10),
        # not normalized allowance units. A trailing 31 days cannot reset early.
        cap=cash.dollars(cfg.get('go_monthly_decision_usd',10))*percent/100
        # All three models: <=1.05M context; upper USD/M includes long context.
        worst=cash.dollars('0.042')*262144/1000000 if model=='jev-1.14' else cash.dollars('0.20')*1050000/1000000
        used=0
        for status,charged,held in db.execute("SELECT status,list_cost,hold FROM calls WHERE route='go' AND (at>=? OR status!='settled')",(now-31*86400,)):
            require(status!='blocked','Go reconciliation required')
            used+=cash.dollars(charged if status=='settled' else held)
        require(used+worst<=cap,'Go decision allowance cap')
    else:
        worst=0
    row=db.execute('INSERT INTO calls(at,lane,route,status,hold) VALUES(?,?,?,?,?)',(now,name,route,'pending',str(worst))).lastrowid
    db.commit()
    return row,worst


def run(req, *, overlay=None, path=None, send=http):
    body=wire(req)
    overlay=config() if overlay is None else overlay
    cfg=overlay.get('decisions',{})
    name,lane,policy=select(req,cfg); model=lane['model']; route=lane['route']
    body['model']=model; url=URLS[route]; budget=token=incident=None
    if req['kind']=='extract': url='https://openrouter.ai/api/alpha/extractions'
    if route in ('openrouter','free'):
        host='Perplexity' if route=='free' else policy.get('provider')
        require(isinstance(host,str) and host,'host pin required')
        body['provider']={'only':[host],'allow_fallbacks':False}
    if lane['funding']=='metered':
        rates,bounds=cash.parse_tariff(policy.get('tariff'))
        if route=='openrouter':
            body['provider']['max_price']=dict(zip(('prompt','completion'),map(float,rates)))
        refusal=paid_refusal(policy,req.get('data_class','private'),encode(body))
        require(not refusal,refusal)
        budget=cash.Budget.from_roster(overlay, policy.get('account'))
        require(len(encode(body).encode())<=bounds[2],'input exceeds approved bound')
        if route=='openrouter':
            price,context=router_quote(model,host,send)
            require(price<=rates[0] and context<=bounds[0],'live tariff exceeds owner quote')
        else:
            require(bounds[0]>=262144 and rates[0]>=cash.dollars('.042'),'insufficient TypeSafe tariff bound')
        key=op_key(policy.get('key_ref'))
    else:
        key=os.environ.get('OPENCODE_API_KEY' if route=='go' else 'OPENROUTER_API_KEY')
        require(bool(key),'missing credential')
        if route=='free':
            incident=cash.free_incident_path(model); cash.check_free_route(incident)
            price,_=router_quote(model,host,send); require(price==0,'free quote required')
    path=db_path() if path is None else path
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS calls(id INTEGER PRIMARY KEY, at REAL, lane TEXT, route TEXT, status TEXT, hold TEXT, cash TEXT, list_cost TEXT, allowance TEXT, input_tokens INTEGER, output_tokens INTEGER, latency REAL)')
        row,worst=reserve(db,name,model,route,cfg)
        if budget:
            # Extractions can split fields across upstream passes, each re-reading state.
            passes=len(body.get('fields',{})) or 1
            token=budget.reserve(model,passes*cash.ceiling_usd(rates,bounds[0],bounds[1]))
        t=time.monotonic(); b=send(url,encode(body),key); elapsed=time.monotonic()-t
        u=b['usage']
        # A partial receipt is still evidence. Never turn missing cost into zero.
        db.execute('UPDATE calls SET input_tokens=?,output_tokens=?,latency=? WHERE id=?',
                   (u.get('input_tokens'),u.get('output_tokens'),elapsed,row)); db.commit()
        cost=cash.dollars(u.get('cost')); go=u.get('opencode',{})
        list_cost=allowance=None; blocked=False
        if route=='go':
            blocked=cost!=0 or go.get('billing_source')!='go'
            if not blocked:
                list_cost=cash.dollars(go.get('list_cost')); allowance=cash.dollars(go.get('allowance'))
                blocked=list_cost>worst
        if incident and cost: cash.record_free_charge(incident,model,cost); blocked=True
        identity=b.get('model')==model and (route not in ('openrouter','free') or b.get('provider')==host)
        db.execute('UPDATE calls SET status=?,cash=?,list_cost=?,allowance=?,input_tokens=?,output_tokens=?,latency=? WHERE id=?',
            ('blocked' if blocked or not identity else 'settled',str(cost),str(list_cost) if list_cost is not None else None,
             str(allowance) if allowance is not None else None,u.get('input_tokens'),u.get('output_tokens'),elapsed,row)); db.commit()
        require(identity,'unexpected served identity; reservation retained')
        if budget: budget.settle(token,cost)
        require(not blocked,'unexpected provider billing; reconciliation required')
        require(not b.get('truncated'),'provider truncated request')
        return {'answer':answer(req,b),'lane':name,'ledger_id':row,'latency_s':elapsed,'cost_usd':str(cost)}
