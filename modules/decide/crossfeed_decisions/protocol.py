"""One text state and one typed question (or a map of extraction fields)."""
import math
import json
import re

def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False)

def require(condition, message):
    if not condition:
        raise ValueError(message)

def wire(r):
    require(isinstance(r,dict) and set(r)<=set('task kind state instructions criteria fields data_class lane'.split()), 'invalid request keys')
    require(isinstance(r.get('task'),str) and re.fullmatch(r'[a-z0-9_-]{1,80}',r['task']), 'task identifier required')
    kind=r.get('kind')
    require(kind in ('choice','score','bool','extract'), 'unsupported question kind')
    require(r.get('data_class','private') in ('public','code','private'), 'invalid data class')
    require(isinstance(r.get('state'),dict) and len(encode(r).encode())<=32000, 'JSON state required; maximum request 32000 bytes')
    # Hosts accept nested image_url/file parts. A typed text request must not
    # expand an approved digest into unapproved bytes fetched by an upstream.
    require(bool(r['state']) and all(isinstance(v,str) for v in r['state'].values())
            and not set(r['state']).intersection({'type','image_url','file','input_audio','assets'}),
            'state must be named plain-text fields, not provider content parts')
    if kind=='extract':
        fields=r.get('fields')
        require(isinstance(fields,dict) and 0<len(fields)<=64 and all(
            isinstance(f,dict) and f.get('type') in ('text','date','number') and set(f)<= {'type','instructions'}
            and isinstance(f.get('instructions',''),str) for f in fields.values()), 'invalid extraction field')
        return dict(state=r['state'],fields=fields)
    c=r.get('criteria')
    require(isinstance(r.get('instructions'),str) and r['instructions'].strip(), 'instructions required')
    if kind=='score':
        require(isinstance(c,list) and 2<=len(c)<=64 and all(isinstance(v,str) and v for v in c), 'ordered score levels required')
    else:
        require(isinstance(c,dict) and 2<=len(c)<=64 and all(isinstance(v,str) and v for v in c.values()), 'label criteria required')
        require(kind!='bool' or set(c)=={'true','false'}, 'bool requires true and false criteria')
    return dict(state=r['state'],questions={'v':dict(type='noul' if kind=='bool' else kind,instructions=r['instructions'],criteria=c)})

def answer(r,b):
    a=b['answers']
    if r['kind']=='extract':
        require(set(a)==set(r['fields']), 'missing extracted fields')
        for k,f in r['fields'].items():
            v=a[k]['value']
            require(a[k]['type']==f['type'] and (v is None or
                (type(v) in (float,int) and math.isfinite(v) if f['type']=='number' else isinstance(v,str))), 'invalid extracted value')
        return {k:x['value'] for k,x in a.items()}
    a=a['v']; k=r['kind']
    require(a['type']==('noul' if k=='bool' else k),'unexpected answer type')
    if k=='choice':
        require(a['choice'] in r['criteria'], 'unrecognized choice')
        return a['choice']
    v=a['score' if k=='score' else 'noul']
    require(type(v) in (float,int) and 0<=v<=(len(r['criteria'])-1 if k=='score' else 1),'invalid numeric answer')
    return v
