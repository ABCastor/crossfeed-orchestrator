"""Hosted lane registry; catalog membership is not permission or quality evidence."""
from data_policy import refusal

GO = ('jev-1.14', 'gemini-decision-1', 'gpt-6-luna-decision')
FREE = ('perplexity/pplx-decider-v1.3:free', 'perplexity/pplx-decider-flash-v1.3:free')
PAID = ('cloudflare/clef', 'cloudflare/clairic', 'scaledown/extract', 'microsoft/microsoft-decision-1.1',
        'typesafe/jev-1.14', 'liquid/d1.3-ultra')
EXTRACT = ('cloudflare/clairic', 'scaledown/extract')
LANES = {f'{route}:{model}': {'kind':'decision', 'route':route, 'model':model,
         'funding':funding, 'types':('extract',) if model in EXTRACT else ('choice','score','bool')}
         for route, models, funding in [('go', GO, 'included'), ('free', FREE, 'verified-free'),
                 ('openrouter', PAID, 'metered'), ('typesafe', ('jev-1.14',), 'metered')]
         for model in models}

# Each slice must match its baseline. Do not combine held-out and easy cases.
# Input shape/policy: dm3, shipped done judge, 3 Dec 2026.
BUILTIN = {'done:choice': {'go:gemini-decision-1': [[20,20,20],[12,12,12]]},
           'bestof:choice': {'go:'+m:[[12,12,12]] for m in GO}}

def measured(slices):
    return isinstance(slices,list) and bool(slices) and all(
        isinstance(s,list) and len(s)==3 and all(type(i) is int for i in s)
        and 0 < s[2] <= s[0] <= s[1] for s in slices)

# BR-DECIDE-001 / BR-DATA-001 / BR-CASH-003
def select(req, cfg):
    evidence = {**BUILTIN, **cfg.get('evidence', {})}.get(req['task']+':'+req['kind'], {})
    for name in evidence:
        lane = LANES.get(name)
        if not lane or not measured(evidence[name]) or req['kind'] not in lane['types']:
            continue
        if req.get('lane') not in (None,name):
            continue
        policy = cfg.get('lanes', {}).get(name)
        if not isinstance(policy,dict) or policy.get('enabled') is not True:
            continue
        if lane['funding']=='metered' and req.get('lane')!=name:
            continue
        ceiling = policy.get('data_policy','public-only') if lane['route']=='go' else 'public-only'
        if not refusal({'data_policy':ceiling}, req.get('data_class','private')):
            return name, lane, policy
    raise ValueError('no enabled lane meeting task evidence, material and funding rules')
