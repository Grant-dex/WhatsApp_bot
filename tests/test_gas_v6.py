"""V6 trace contracts in temporary SQLite, independent of optional model binaries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
import os
import sys
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'),str(ROOT/'tests')]
from test_reliability import ReliabilityTestCase
import database as db
import gas_monitor as monitor
import gas_review
from admin_api import router
import tenancy


class MonitorTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        self.cid = self.add_customer('TEST-PRIVATE-ACCOUNT')
        self.mid = db.save_message(self.cid,'inbound','private text')
        db.set_customer_ai_pause(self.cid,datetime.now()+timedelta(hours=1))
        app = FastAPI()
        app.include_router(router)
        self.api = self.enterContext(TestClient(app))
        self.enterContext(patch.dict(os.environ,WHATSAPP_GAS_V5_MODEL='simulation'))
        self.answer = dict(action='answer',status='review',reason='private reason',
                           tools=['gas_rag_v4'],sources=[dict(id='D1',text='private spec')],
                           context={},draft='private draft')
        self.planner = self.enterContext(patch('gas_review.recompute',return_value=self.answer))

    def preview(self):
        r = self.api.post(f'/admin/api/agent/draft/{self.cid}/{self.mid}')
        self.assertEqual(r.status_code,200)
        return r.json()

    def test_empty(self):
        r = self.api.get('/admin/api/agent/monitor')
        self.assertEqual(r.headers['cache-control'],'no-store')
        self.assertIsNone(r.json()['summary']['approval'])
        self.assertIsNone(r.json()['summary']['p95'])
        self.assertEqual(self.api.get('/admin/api/agent/monitor?limit=501').status_code,422)

    def test_lifecycle_and_redaction(self):
        a,b = self.preview(), self.preview()
        d = self.api.post(f'/admin/api/agent/review/{self.cid}/{self.mid}',
                          json={'token':b['review_token'],'decision':'approve'})
        self.assertEqual(d.status_code,200)
        data = self.api.get('/admin/api/agent/monitor').json()
        self.assertEqual(data['summary']['outcomes'],{'approve':1,'replaced':1})
        self.assertEqual(data['summary']['reviewed'],1)
        self.assertEqual(data['summary']['approval'],100)
        self.assertEqual(data['rows'][1]['trace'],a['trace_id'])
        for needle in ['private',a['review_token'],b['review_token'],'customer_id','inbound_id']:
            self.assertNotIn(needle,json.dumps(data).lower())

    def test_feedback_persistence_and_conflicts(self):
        t = self.preview()['trace_id']
        path = f'/admin/api/agent/monitor/{t}/feedback'
        self.assertEqual(self.api.post(path,json=dict(tag='free text',revision=0)).status_code,409)
        self.assertEqual(self.api.post(path,json=dict(tag='memory',revision=0)).status_code,200)
        self.assertEqual(self.api.post(path,json=dict(tag='correct',revision=0)).status_code,409)
        db.close_db()
        self.assertEqual(monitor.dashboard()['summary']['feedback'],{'memory':1})
        self.assertEqual(self.api.post(path,json=dict(tag='correct',revision=1)).status_code,200)
        self.assertEqual(monitor.dashboard()['summary']['feedback'],{'correct':1})
        self.assertFalse(self.outbound_rows(self.cid))

    def test_concurrent_feedback(self):
        trace = self.preview()['trace_id']
        with ThreadPoolExecutor(max_workers=2) as ex:
            saved = list(ex.map(lambda tag:monitor.feedback(trace,tag,0),['correct','intent']))
        self.assertEqual(sum(saved),1)

    def test_tenant_guard(self):
        trace = self.preview()['trace_id']
        token = tenancy.set_current(tenancy.Tenant('tenant-b','b@example.invalid',Path(self.tmp.name)/'missing'))
        try:
            self.assertIsNone(monitor.dashboard())
            self.assertFalse(monitor.feedback(trace,'correct',0))
        finally:
            tenancy.reset_current(token)

    def test_expired_and_changed(self):
        self.preview()
        with patch('gas_monitor.time.time',return_value=9999999999):
            self.assertEqual(monitor.dashboard()['summary']['outcomes'],{'expired':1})
        db.save_message(self.cid,'inbound','next')
        self.assertEqual(monitor.dashboard()['summary']['outcomes'],{'stale':1})

    def test_failed_tool_does_not_persist_exception_text(self):
        def broken():
            raise TimeoutError('sensitive')
        def step(*args):
            try:
                monitor.timed('gas_rag_v4',broken)
            except TimeoutError:
                return dict(action='handoff',status='handoff',reason='工具异常',draft='',sources=[],tools=[])
        self.planner.side_effect = step
        self.preview()
        data = monitor.dashboard()
        self.assertEqual(data['summary']['reasons'],{'exception':1})
        self.assertFalse(data['rows'][0]['steps'][0]['ok'])
        self.assertNotIn('sensitive',json.dumps(data))

    def test_nearest_rank_and_denominator(self):
        rows = [dict(ms=i,outcome='handoff',action='handoff',reason='policy',feedback=None)
                for i in range(1,21)]
        rows[0].update(action='answer',outcome='approve')
        rows[1].update(action='order',outcome='reject')
        summary = monitor.summary(rows)
        self.assertEqual(summary['approval'],50)
        self.assertEqual(summary['p95'],19)
        self.assertEqual(summary['reasons'],{'policy':18})
