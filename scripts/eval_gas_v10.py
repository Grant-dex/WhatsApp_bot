"""Paired V9/V10 offline replay. The classifier was trained on the development split only."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eval_gas500 import read_data, FIXTURE
import database as db
from config import load_config
from gas_rag import build
from gas_review import recompute
from gas_v10 import predict


def evaluate(model,out,*,v11=False):
    rows=read_data()+[json.loads(line) for line in FIXTURE.with_name('gas119.jsonl').read_text().splitlines()]
    assert len({r['message'].casefold().strip() for r in rows})==len(rows)==619
    out.mkdir(exist_ok=True,parents=True)
    stats={}
    with TemporaryDirectory() as tmp, patch.dict(os.environ,WHATSAPP_BOT_DATA_DIR=tmp,
            WHATSAPP_GAS_V5_MODEL=str(model),GAS_V8='1',GAS_V9='1',GAS_V8_FLASH='0',GAS_V8_MODEL_PLAN='0',
            GAS_V7_PROMPT='off'),patch('gas_flash.request') as cloud:
        root=Path(tmp).resolve()
        cfg=root/'config.yaml'
        cfg.write_text('database:\n  path: replay.db\n')
        load_config(str(cfg))
        conn=db.get_connection()
        assert Path(conn.execute('PRAGMA database_list').fetchone()[2]).resolve()==root/'replay.db'
        build([FIXTURE.parent/'gas_v4/DemoSpec.pdf'],root/'gas_v4.sqlite',model)
        if v11:
            from gas_knowledge import build as guides
            guides(sorted((FIXTURE.parent/'gas_v11').glob('*.md')),root/'gas_guides.sqlite',model)
        detail=[]
        for i,r in enumerate(rows):
            split='extra119' if i>=500 else r['split']
            counts=stats.setdefault(split,Counter())
            counts['cases']+=1
            item=dict(id=r['id'],split=split,expected=r['primary_intent'],language=r['language'])
            if split!='development':
                top,score=predict(r['message'])
                item['prediction']=top
                counts['top1_correct']+=top==r['primary_intent']
                counts['confident']+=score>=0.42
                counts['confident_correct']+=score>=0.42 and top==r['primary_intent']
            for version in (('v10','v11') if v11 else ('v9','v10')):
                os.environ['GAS_V10']='0' if version=='v9' else '1'
                os.environ['GAS_V11']='1' if version=='v11' else '0'
                cid=db.get_or_create_customer(version+r['id'])['id']
                with db.db_write() as tx:
                    tx.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,'processing')",(cid,str(cid)))
                mid=db.save_message(cid,'inbound',r['message'])
                v=recompute(cid,(mid,r['message']))
                item[version]=dict(action=v['action'],queue=v.get('queue'),reason=v['reason'])
                counts[version+'_drafts']+=bool(v['draft'])
                counts[version+'_unknown']+=v['reason'].startswith('本轮意图不明确')
                counts[version+'_handoff']+=v['status']=='handoff'
                counts[version+'_optout_drafts']+=r['primary_intent']=='opt_out' and bool(v['draft'])
                counts[version+'_errors']+=v['reason']=='本地工具异常，请人工核对'
                if v11:
                    counts[version+'_guides']+='guide_search' in v['tools']
                    counts[version+'_comparisons']+=len(v.get('comparison',[]))>1
                if split!='development' and version==('v11' if v11 else 'v10'):
                    shown=v.get('queue') not in ('待人工分流',None)
                    counts['routed']+=shown
                    counts['routed_correct']+=shown and top==r['primary_intent']
            detail.append(item)
        cloud.assert_not_called()
        assert not conn.execute("SELECT 1 FROM conversations WHERE direction='outbound'").fetchone()
        db.close_db()
    for name,payload in [('summary',stats),('routes',detail)]:
        (out/(name+'.json')).write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(stats))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--model',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--v11',action='store_true',help='Compare V10 and V11 with sample guides')
    args=p.parse_args()
    evaluate(args.model,args.out,v11=args.v11)
