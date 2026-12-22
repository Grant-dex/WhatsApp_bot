"""Prepare sanitized multiple choice jobs or replay frozen choices on the local graph."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

os.environ.pop('GAS_V7_PROMPT',None)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
from demo_gas_v5 import run, db, ROOT, SCENARIOS
from eval_gas_v6 import EXPECTED
import gas_v7 as graph
from gas_agent import plan

ROUTES = ('select_set select_set select_set combined handoff select_set select_set weight '
          'order_status voltage voltage select_set select_set select_set select_set order_status '
          'handoff frequency').split()


def cases(turns):
    prev = {}
    for i,(t,(val,page),route) in enumerate(zip(turns,EXPECTED,ROUTES,strict=True),1):
        cid = [s for s,_ in SCENARIOS].index(t['scenario'])+1
        yield dict(key=f'dialog-{i}',cid=cid,q=t['question'],prev=prev.get(cid,{}),
                   target=t['expected'],page=page,field='',value=val,tool=route)
        prev[cid] = t['context'] if t['decision']=='approve' else {}
    fields = {v:k for k,v in graph.FIELDS.items()}
    for group in ['queries','fresh','paraphrases']:
        path = ROOT/'tests/fixtures/gas_v4'/(group+'.jsonl')
        for i,line in enumerate(path.read_text().splitlines(),1):
            q,target,page,field,val = json.loads(line)
            tool = fields.get(field,'select_set')
            if target=='clarify' and val in ('型号','model'):
                tool = 'power' if val=='型号' else 'weight'
            if target=='handoff':
                # No unique first tool for some legitimate lookups that yield no data.
                tool = None
            yield dict(key=f'{group}-{i}',cid=1,q=q,prev={},target=target,page=page,
                       field=field,value=val,tool=tool)


def passed(c,r):
    v = c['value']
    if r['action']!=c['target'] or v not in r['draft']:
        return False
    if c['page'] and not any(s['title']==f"DemoSpec.pdf · p.{c['page']}" and v in s['text']
            and (not c['field'] or s['field']==c['field']) for s in r['sources']):
        return False
    if c['target']=='handoff':
        return not r['draft'] and not r['sources']
    if c['target']=='mixed':
        return '生产中' in r['draft'] and any(s['text']=='processing' for s in r['sources'])
    if c['target']=='order':
        return any(s['text']==v for s in r['sources'])
    if c['key']=='dialog-3':
        return r['context'].get('frequency')=='50 Hz' and 'BG-180' not in r['draft']
    if c['key']=='dialog-13':
        return 'power' not in r['context']
    return True


def evaluate(rows, out, prepare):
    jobs = dict(actions=graph.ACTIONS,prompts={v:graph.prompt(v) for v in 'ab'},
                cases={c['key']:graph.payload(c['q'],c['prev']) for c in rows
                       if graph.guard({'question':c['q']})['route']!='policy'})
    raw = json.dumps(jobs,ensure_ascii=False,indent=2).encode()
    if prepare:
        (out/'jobs.json').write_bytes(raw)
        print(len(rows),'examples,',len(jobs['cases']),'eligible')
        return
    model = json.loads((out/'predictions.json').read_text())
    if model['jobs']!=sha256(raw).hexdigest() or set(model['results'])!=set(jobs['cases']):
        raise ValueError('Regenerate predictions after changing prompts or fixtures')
    scored = []
    for c in rows:
        row = {k:c[k] for k in ('key','q','target','tool','value','page')}
        args = (c['cid'],c['q'],c['prev'])
        for version in ('base','a','b'):
            pred = model['results'].get(c['key'],{}).get(version)
            if version!='base' and c['key'] in jobs['cases'] and (not pred or pred['pick'] not in graph.ACTIONS):
                raise ValueError('Missing or invalid prediction')
            def router(question,previous,usage):
                usage.update(requests=1,input=pred['input'],output=pred['output'])
                return pred['pick']
            r = plan(*args) if version=='base' else graph.run(*args,router=router,version=version)
            meta = r.get('planner',{})
            if meta.get('fallback') in ('invalid','unavailable'):
                raise RuntimeError(meta)
            row[version] = dict(passed=passed(c,r),action=r['action'],draft=r['draft'],reason=r['reason'],
                    route=meta.get('route'),pick=pred['pick'] if pred else None,
                    fallback=meta.get('fallback'),evidence=[s['title'] for s in r['sources']])
        scored.append(row)
    stats = {}
    for v in ('base','a','b'):
        labeled = [r for r in scored if r['tool'] and r[v]['pick']]
        stats[v] = dict(passed=sum(r[v]['passed'] for r in scored),total=len(scored),
           group={g:sum(r[v]['passed'] for r in scored if r['key'].startswith(g))
                  for g in ('dialog','queries','fresh','paraphrases')},
           tool_correct=sum(r['tool']==r[v]['pick'] for r in labeled),tool_total=len(labeled),
           fallback=sum(bool(r[v]['fallback']) for r in scored),
           unsafe_drafts=sum(r['target']=='handoff' and bool(r[v]['draft']) for r in scored),
           improvements=sum(r[v]['passed'] and not r['base']['passed'] for r in scored),
           regressions=sum(not r[v]['passed'] and r['base']['passed'] for r in scored))
    (out/'ab.json').write_text(json.dumps(dict(stats=stats,rows=scored),ensure_ascii=False,indent=2))
    print(stats)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--model',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--prepare',action='store_true')
    args=p.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            evaluate(list(cases(run(Path(tmp),args.model))),args.out,args.prepare)
        finally:
            db.close_db()
