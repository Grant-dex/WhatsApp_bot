"""Loopback-only synthetic workbench. No bridge, outbound endpoints, keys or live tenant."""
import argparse
import asyncio
from datetime import datetime,timedelta
import os
from pathlib import Path
import secrets
import sys
import tempfile

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
import uvicorn

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import database as db
from admin_api import router
import bot_state
from config import load_config
from gas_rag import build
import gas_tasks
from message_router import handle_incoming_message

SAMPLES=[
    ('Mali · 泰国农场','沼气150千瓦，连续运行，60Hz'),
    ('Omar · UAE','NG-210S voltage? Has my order shipped?'),
    ('Ana · Brazil','Looking for 120 kW on natural gas'),
    ('李工 · 项目采购','请给我最终报价，周五能交货吗？'),
]


def setup(folder,model):
    os.environ.update(WHATSAPP_BOT_DATA_DIR=str(folder),WHATSAPP_GAS_V5_MODEL=str(model),
                      GAS_V8='1',GAS_V7_PROMPT='off',GAS_V8_MODEL_PLAN='0',
                      LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    cfg=folder/'config.yaml'
    cfg.write_text('database:\n  path: demo.db\nbusiness:\n  quiet_hours_start: 0\n  quiet_hours_end: 0\n')
    load_config(str(cfg))
    if Path(db.get_connection().execute('PRAGMA database_list').fetchone()[2]).resolve()!=folder.resolve()/'demo.db':
        raise RuntimeError('Expected isolated DB')
    bot_state.set_paused(False)
    bot_state.set_proactive_followups_enabled(True)
    build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],folder/'gas_v4.sqlite',model)
    for i,(name,q) in enumerate(reversed(SAMPLES)):
        phone=f'SIM-{i}'
        cid=db.get_or_create_customer(phone,name)['id']
        with db.db_write() as tx:
            tx.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,'processing')",(cid,phone))
        asyncio.run(handle_incoming_message(phone,q,secrets.token_hex(12)))
    gas_tasks.tick()


class Choice(BaseModel):
    cid:int
    trace:str


class Incoming(BaseModel):
    cid:int
    text:str=Field(min_length=1,max_length=600)


def create(port):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    paths=('/admin/api/agent/workspace','/admin/api/agent/draft/','/admin/api/agent/wiki/')
    for endpoint in router.routes:
        if endpoint.path.startswith(paths):
            app.router.routes.append(endpoint)

    @app.middleware('http')
    async def local(request:Request,call_next):
        host=f'127.0.0.1:{port}'
        if request.headers.get('host')!=host or (request.method=='POST' and request.headers.get('origin')!='http://'+host):
            from fastapi.responses import Response
            return Response(status_code=403)
        response=await call_next(request)
        response.headers['X-Frame-Options']='DENY'
        return response

    @app.get('/')
    def home():
        return HTMLResponse("""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>V8 · 海外售前 Agent 工作台</title>
<link rel="stylesheet" href="/desk.css"><style>body{background:#f3f7f6;margin:0;padding:3vw}</style>
<main></main><script src="/desk.js"></script><script>loadGasDesk(document.querySelector('main'),0,true)</script></html>""")

    @app.get('/desk.js')
    def js():
        return FileResponse(ROOT/'src/static/assets/gas-desk.js')

    @app.get('/desk.css')
    def css():
        return FileResponse(ROOT/'src/static/assets/gas-desk.css')

    @app.post('/admin/api/agent/demo/inbound')
    async def inbound(req:Incoming):
        c=db.get_connection().execute('SELECT phone FROM customers WHERE id=?',(req.cid,)).fetchone()
        if not c or not req.text.strip():
            raise HTTPException(400)
        await handle_incoming_message(c[0],req.text.strip(),secrets.token_hex(12))
        await asyncio.to_thread(gas_tasks.tick)
        return {'ok':True}

    @app.post('/admin/api/agent/demo/confirm')
    def confirm(req:Choice):
        r=next((r for r in gas_tasks.workspace()['rows'] if r['cid']==req.cid and r['trace']==req.trace),None)
        if not r or r['state'] not in ('waiting','approve','completed'):
            raise HTTPException(409)
        text=gas_tasks.follow_text(r['result']) if r['state']=='completed' else r['result']['draft']
        db.save_message(req.cid,'outbound',text,status='sent',send_kind='manual',dedupe_content_window_seconds=5)
        gas_tasks.tick()
        return {'ok':True}

    @app.post('/admin/api/agent/demo/advance')
    def advance(req:Choice):
        with db.db_write() as tx:
            r=tx.execute("SELECT mid FROM gas_tasks WHERE customer_id=? AND trace=? AND state='scheduled'",
                         (req.cid,req.trace)).fetchone()
            if not r:
                raise HTTPException(409)
            # Shift the entire synthetic thread together to preserve inbound/outbound ordering.
            rows=tx.execute('SELECT id,sent_at FROM conversations WHERE customer_id=?',(req.cid,)).fetchall()
            tx.executemany('UPDATE conversations SET sent_at=? WHERE id=?',
                           [((datetime.fromisoformat(ts)-timedelta(hours=49)).isoformat(),mid)
                            for mid,ts in rows])
        gas_tasks.tick()
        return {'ok':True}
    return app


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--port',type=int,default=18808)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        try:
            setup(Path(folder),args.model)
            uvicorn.run(create(args.port),host='127.0.0.1',port=args.port)
        finally:
            db.close_db()
