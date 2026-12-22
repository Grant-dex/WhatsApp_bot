"""Exercise the real draft/review routes via ASGI, without web server or WhatsApp."""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import database as db
from admin_api import router
from config import load_config
from gas_rag import build

SCENARIOS = [
    ('从询盘到改型', [
        ('农场有沼气，帮我选型。','clarify'),
        ('150千瓦，连续运行，60Hz','candidate'),
        ('项目改成50Hz，其他不变','candidate'),
        ('那它的电压呢？我的订单发货了吗？','mixed'),
        ('给我最终报价，周五能到吗？','handoff')]),
    ('英文询盘与订单', [
        ('Looking for 120 kW on natural gas','clarify'),
        ('Continuous, 50 Hz','candidate'),
        ('How heavy is it?','answer'),
        ('Has my order shipped?','order')]),
    ('补全型号', [('想确认电压','clarify'),('NG-210S','answer')]),
    ('项目切换', [('天然气常用，100千瓦','candidate'),('新项目，只知道气源是沼气','clarify')]),
    ('条件冲突', [('120千瓦，天然气','clarify'),('沼气','handoff')]),
    ('多笔订单', [('帮我查订单到哪了','handoff')]),
    ('拒绝联系', [('Please do not contact me','handoff')]),
    ('驳回草稿', [('NG-125 frequency?','answer')]),
]


def chat(client):
    cid = db.get_or_create_customer('SANDBOX-1')['id']
    db.set_customer_ai_pause(cid,datetime.now()+timedelta(hours=1))
    with db.db_write() as tx:
        tx.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,'processing')",
                   (cid,'DEMO-CHAT'))
    print('离线模拟 · 虚构目录及订单 · 回车退出。输入 /reset 开始新项目。')
    while True:
        question = input('客户 > ').strip()
        if not question:
            break
        if question == '/reset':
            db.save_message(cid,'outbound','[new session]',status='sent',send_kind='manual')
            print('已隔开上个项目。')
            continue
        mid = db.save_message(cid,'inbound',question)
        suffix = f'/{cid}/{mid}'
        r = client.post('/admin/api/agent/draft'+suffix,json={}).raise_for_status().json()
        print(' → '.join(r['tools']),r['context'],*r['changes'])
        print(r['draft'] or r['reason'])
        for s in r['sources']:
            print(' ·',s['title'],s['text'])
        if not r['review_token']:
            print('转人工。输入 /reset 可开始新一轮模拟。')
            continue
        ok = input('输入 y 模拟批准和人工回复，其余输入驳回 > ').strip().lower()=='y'
        body = dict(token=r['review_token'],decision='approve' if ok else 'reject')
        reply = client.post('/admin/api/agent/review'+suffix,json=body).json()
        if reply.get('draft'):
            db.save_message(cid,'outbound',reply['draft'],status='sent',send_kind='manual')
            print('仅写入临时对话记录。')
        else:
            print(reply.get('error','已驳回。'))


def run(folder, model, interactive=False):
    os.environ.update(WHATSAPP_BOT_DATA_DIR=str(folder),WHATSAPP_GAS_V5_MODEL=str(model))
    cfg = folder/'config.yaml'
    cfg.write_text('database:\n  path: demo.db\n',encoding='utf8')
    load_config(str(cfg))
    conn = db.get_connection()
    if Path(conn.execute('PRAGMA database_list').fetchone()[2]).resolve() != (folder/'demo.db').resolve():
        raise RuntimeError('Not the demo database')
    build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],folder/'gas_v4.sqlite',model)
    app = FastAPI()
    app.include_router(router)
    traces = []
    with TestClient(app) as client:
        if interactive:
            return chat(client)
        for n,(name,turns) in enumerate(SCENARIOS):
            cid = db.get_or_create_customer(f'TEST-{n}')['id']
            db.set_customer_ai_pause(cid,datetime.now()+timedelta(hours=1))
            for i in range(2 if name=='多笔订单' else 1):
                with db.db_write() as tx:
                    tx.execute('INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,?)',
                               (cid,f'DEMO-{n}-{i}','shipped' if n==1 else 'processing'))
            for question,expected in turns:
                mid = db.save_message(cid,'inbound',question)
                suffix = f'/{cid}/{mid}'
                result = client.post('/admin/api/agent/draft'+suffix,json={}).raise_for_status().json()
                token = result.pop('review_token')
                if result['action']!=expected:
                    raise AssertionError((question,result))
                decision = 'handoff'
                if token:
                    decision = 'reject' if name=='驳回草稿' else 'approve'
                    payload = dict(token=token,decision=decision)
                    reply = client.post('/admin/api/agent/review'+suffix,json=payload).raise_for_status().json()
                    if reply['draft']!=(result['draft'] if decision=='approve' else ''):
                        raise AssertionError('Review mismatch')
                    if decision=='approve' and question!=turns[-1][0]:
                        # This is a synthetic fixture row, never a transport call.
                        db.save_message(cid,'outbound',reply['draft'],status='sent',send_kind='manual')
                for row in result['sources']:
                    row.pop('updated_at',None)
                traces.append(dict(scenario=name,question=question,expected=expected,
                                   decision=decision,**result))
    count = conn.execute("SELECT count(*) FROM conversations WHERE direction='outbound' AND send_kind!='manual'").fetchone()[0]
    if count:
        raise AssertionError('Unexpected non-manual message')
    return traces


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model',type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out',type=Path)
    mode.add_argument('--chat',action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            data = run(Path(tmp),args.model,args.chat)
        finally:
            db.close_db()
    if args.chat:
        sys.exit(0)
    args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    print(len(SCENARIOS),'synthetic conversations,',len(data),'verified decisions')
