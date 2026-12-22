"""Rebuild synthetic benchmarks in a temporary tenant and exit nonzero on regression."""
import argparse
import json
from pathlib import Path
import tempfile

from demo_gas_v5 import run, db
from eval_gas_v4 import evaluate
from gas_monitor import dashboard, feedback

# The expected values are independent of the actual preview, including the corrected model.
EXPECTED = [
    ('功率',None), ('BG-180',5), ('BG-320',8), ('400 V',8), ('',None),
    ('duty',None), ('NG-125',1), ('2010 kg',1), ('shipped',None),
    ('型号',None), ('480 V',3), ('NG-125',1), ('功率',None),
    ('工况',None), ('',None), ('',None), ('',None), ('50 Hz',1),
]


def verify_turns(turns, data):
    runs = {row['trace']:row for row in data['rows']}
    if len(turns)!=len(EXPECTED) or len(runs)!=len(turns):
        raise ValueError('Lost or duplicate traces')
    cases = []
    for i,(turn,(value,page)) in enumerate(zip(turns,EXPECTED,strict=True)):
        row = runs.pop(turn['trace_id'])
        sources = turn['sources']
        ok = (turn['expected']==row['action']==turn['action'] and row['outcome']==turn['decision']
              and value in turn['draft'] and all(s['ok'] for s in row['steps']))
        if page:
            ok &= any(s['title']==f'DemoSpec.pdf · p.{page}' and value in s['text'] for s in sources)
        if turn['action']=='mixed':
            ok &= ('生产中' in turn['draft'] and row['orders_count']==1 and row['docs']==1
                   and any(s['text']=='processing' for s in sources))
        if turn['action']=='handoff':
            ok &= not sources and not turn['draft']
        if i==2:
            ok &= turn['context'].get('frequency')=='50 Hz' and 'BG-180' not in turn['draft']
        if i==12:
            ok &= 'power' not in turn['context']
        cases.append(dict(case=i+1,scenario=turn['scenario'],passed=ok,expected=turn['expected']))
    return cases


def main(model, out):
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as folder:
        try:
            turns = run(Path(folder),model)
            data = dashboard()
            cases = verify_turns(turns,data)
            # Feedback is a UI fixture, not a ground-truth label or score.
            for i in [1,2,3,6,7,17]:
                tag = 'wording' if i==17 else 'correct'
                if not feedback(turns[i]['trace_id'],tag,0):
                    raise ValueError('Feedback failed')
            sample = dashboard()
            sample['synthetic'] = True
            (out/'monitor.json').write_text(json.dumps(sample,ensure_ascii=False,indent=2),encoding='utf8')
        finally:
            db.close_db()
    groups = {'agent':dict(passed=sum(x['passed'] for x in cases),total=len(cases))}
    failures = [r for r in cases if not r['passed']]
    for dataset in ('queries','fresh'):
        evaluate(model,out/dataset,dataset)
        group = json.loads((out/dataset/'summary.json').read_text())
        groups[dataset] = {k:group[k] for k in ('passed','total','recall@1','recall@3')}
        results = json.loads((out/dataset/'results.json').read_text())
        failures.extend(dict(dataset=dataset,case=i+1,question=r['question'],expected=r['expected'],
                             actual=r['action'],rank=r.get('rank')) for i,r in enumerate(results) if not r['passed'])
    # Both historical sets are regression fixtures after the dry-weight fix.
    checks = {'dialog':groups['agent']['passed']==18,
              'catalog':groups['queries']['passed']==40 and groups['fresh']['passed']==18,
              'top3':groups['queries']['recall@3']>=.95 and groups['fresh']['recall@3']==1,
              'no_new_misses':not failures}
    report = dict(groups=groups,checks=checks,passes=all(checks.values()),failures=failures,turns=cases)
    (out/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(groups,checks,failures)
    return report['passes']


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    raise SystemExit(0 if main(args.model,args.out) else 1)
