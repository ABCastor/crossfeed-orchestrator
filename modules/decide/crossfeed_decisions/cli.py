"""CLI and on-demand newline-framed JSON-RPC stdio MCP. No socket or daemon."""
from http.client import HTTPException
import argparse
import json
import sqlite3
import sys
import subprocess
from contextlib import closing
from .engine import run, db_path
from .roster import LANES
from .protocol import require

ERRORS=(ValueError,KeyError,TypeError,OSError,HTTPException,sqlite3.Error,subprocess.SubprocessError)
SCHEMA={'type':'object','required':['task','kind','state'],'properties':{
    'task':{'type':'string'},'kind':{'enum':['choice','score','bool','extract']},
    'state':{'type':'object'},'instructions':{'type':'string'},'criteria':{'oneOf':[{'type':'object'},{'type':'array'}]},
    'fields':{'type':'object'},'data_class':{'enum':['public','code','private']},'lane':{'type':'string'}},'additionalProperties':False}

def rpc(q):
    require(isinstance(q,dict) and q.get('jsonrpc')=='2.0','invalid JSON-RPC request')
    if 'id' not in q: return None
    method=q.get('method'); p=q.get('params',{})
    if method=='initialize':
        result={'protocolVersion':'2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'crossfeed-decisions','version':'0.1.0'}}
    elif method=='ping': result={}
    elif method=='tools/list':
        result={'tools':[{'name':'decide','description':'Run one evidence-qualified hosted decision. Unknown material is private.',
                         'inputSchema':SCHEMA}]}
    elif method=='tools/call' and p.get('name')=='decide':
        try: result={'content':[{'type':'text','text':json.dumps(run(p['arguments']))}]}
        except ERRORS as exc: result={'isError':True,'content':[{'type':'text','text':str(exc)}]}
    else: return {'jsonrpc':'2.0','id':q['id'],'error':{'code':-32601,'message':'Unknown method or tool'}}
    return {'jsonrpc':'2.0','id':q['id'],'result':result}

def main(argv):
    ap=argparse.ArgumentParser(prog='crossfeed decide')
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--request',metavar='FILE',help='typed JSON; use - for stdin')
    for flag in ('mcp','roster','usage'): group.add_argument('--'+flag,action='store_true')
    a=ap.parse_args(argv)
    try:
        if a.mcp:
            for line in sys.stdin:
                try: result=rpc(json.loads(line))
                except ERRORS: result={'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}
                if result is not None: print(json.dumps(result),flush=True)
            return 0
        if a.roster: result=LANES
        elif a.usage:
            path=db_path()
            if not path.exists(): result=[]
            else:
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                    db.row_factory=sqlite3.Row
                    result=[dict(r) for r in db.execute('SELECT * FROM calls ORDER BY id DESC LIMIT 100')]
        else:
            if a.request=='-': req=json.load(sys.stdin)
            else:
                with open(a.request) as f: req=json.load(f)
            result=run(req)
        print(json.dumps(result)); return 0
    except ERRORS as exc:
        print('decision refused: '+str(exc),file=sys.stderr); return 3
