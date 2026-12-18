"""Compare raw evidence ranking, grounded values and routing on fixed synthetic cases."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from gas_rag import build, answer, rank, CODE, clean
DATA = ROOT/'tests/fixtures/gas_v4'


def evaluate(model, dest, dataset='queries'):
    predictions = []
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp)/'gas_v4.sqlite'
        size = build([DATA/'DemoSpec.pdf'],index,model)
        with closing(sqlite3.connect(index)) as db:
            db.row_factory = sqlite3.Row
            for line in (DATA/(dataset+'.jsonl')).read_text(encoding='utf8').splitlines():
                q, expected, page, field, value = json.loads(line)
                item = answer(q,index,model)
                sources = item['sources']
                if expected == 'answer':
                    code = '-'.join(CODE.search(clean(q)).groups()).upper()
                    ranked = rank(db,clean(q).casefold(),model,code)
                    item['rank'] = next((i for i,r in enumerate(ranked,1)
                                         if r['loc']==f'p.{page}' and r['field']==field),None)
                cited = bool(sources) and all(s['title']==f'DemoSpec.pdf · p.{page}' for s in sources)
                if expected == 'answer':
                    cited = cited and len(sources)==1 and sources[0]['field']==field and value in sources[0]['text']
                if expected == 'candidate':
                    cited = (cited and len(sources)==4 and all(s['code']==value and
                             s['text'].split(': ')[1] in item['draft'] for s in sources))
                passed = (item['action']==expected and value in item['draft'] and
                          (cited if page else not sources) and (expected!='handoff' or not item['draft']))
                predictions.append(dict(question=q,expected=expected,page=page,field=field,
                                        value=value,passed=passed,**item))
    summary = dict(facts=size,total=len(predictions),passed=sum(r['passed'] for r in predictions))
    for k in ('answer','candidate','clarify','handoff'):
        group = [r for r in predictions if r['expected']==k]
        summary[k]=[sum(r['passed'] for r in group),len(group)]
    for n in [1,3]:
        summary[f'recall@{n}'] = sum(0 < (r.get('rank') or 0) <= n for r in predictions)/summary['answer'][1]
    dest.mkdir(exist_ok=True,parents=True)
    for key,obj in [('results',predictions),('summary',summary)]:
        (dest/(key+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
    print(summary)
    for r in predictions:
        if not r['passed']:
            print(r['question'],r['action'],r['reason'])


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--model',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--dataset',choices=['queries','fresh'],default='queries')
    args=p.parse_args()
    evaluate(args.model,args.out,args.dataset)
