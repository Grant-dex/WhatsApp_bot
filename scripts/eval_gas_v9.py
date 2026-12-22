"""Compare review routes on synthetic data without paid calls, credentials or a bridge."""
from collections import Counter
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from eval_gas500 import read_data
import database as db
from config import load_config
from gas_rag import build
from gas_review import recompute

ROOT=Path(__file__).resolve().parents[1]
GREETINGS=['你好','在吗？','谢谢！','好的','Hi','thank you','OK','مرحبا','Hola','bonjour','oi','Hallo']
TECH={'technical_inquiry','product_selection','order_status'}


def compare(model,out):
    rows=read_data()
    with TemporaryDirectory() as tmp, patch.dict(os.environ,WHATSAPP_BOT_DATA_DIR=tmp,
        GAS_V8='1',WHATSAPP_GAS_V5_MODEL=str(model),GAS_V8_FLASH='0',GAS_V7_PROMPT='off',GAS_V8_MODEL_PLAN='0'):
        path=Path(tmp)
        cfg=path/'config.yaml'
        cfg.write_text('database:\n  path: replay.db\n')
        load_config(str(cfg))
        conn=db.get_connection()
        assert Path(conn.execute('PRAGMA database_list').fetchone()[2]).resolve()==(path/'replay.db').resolve()
        build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],path/'gas_v4.sqlite',model)
        summary={}
        details=[]
        for version in ('v8','v9'):
            os.environ['GAS_V9']='1' if version=='v9' else '0'
            for split in ('development','holdout','greetings'):
                items=[r for r in rows if r['split']==split]
                if split=='greetings':
                    items=[dict(id='chat-'+str(i),message=s,primary_intent='chat') for i,s in enumerate(GREETINGS)]
                counts=Counter()
                start=time.perf_counter()
                for r in items:
                    cid=db.get_or_create_customer(version+'-'+r['id'])['id']
                    with db.db_write() as tx:
                        tx.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,'processing')",(cid,str(cid)))
                        if split=='greetings':
                            tx.execute("INSERT INTO gas_project VALUES(?,1,0,'{}',?)",
                                       (cid,json.dumps({'power':{'value':'150 kW','source':1}})))
                    mid=db.save_message(cid,'inbound',r['message'])
                    v=recompute(cid,(mid,r['message']))
                    intent=r['primary_intent']
                    counts['cases']+=1
                    counts['handoff']+=v['status']=='handoff'
                    counts['drafts']+=bool(v['draft'])
                    counts['social_pass']+=split=='greetings' and bool(v['draft']) and not v['context'] and '150' not in v['draft']
                    counts['tech_cases']+=intent in TECH
                    counts['tech_drafts']+=intent in TECH and bool(v['draft'])
                    counts['optout_drafts']+=intent=='opt_out' and bool(v['draft'])
                    counts['other_drafts']+=intent not in TECH and split!='greetings' and bool(v['draft'])
                    counts['errors']+=v['reason']=='本地工具异常，请人工核对'
                    details.append(dict(id=r['id'],split=split,version=version,expected=intent,action=v['action'],
                                        review=v['status']=='review',reason=v['reason']))
                summary[version+'_'+split]=dict(counts,seconds=round(time.perf_counter()-start,3))
        assert not conn.execute("SELECT 1 FROM conversations WHERE direction='outbound'").fetchone()
        db.close_db()
    out.mkdir(exist_ok=True,parents=True)
    for name,payload in [('summary',summary),('routes',details)]:
        (out/(name+'.json')).write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--model',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    compare(a.model,a.out)
