"""V5 uses synthetic conversations and a local, read-only catalog. No network."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'),str(ROOT/'tests')]
from test_reliability import ReliabilityTestCase
from admin_api import agent_draft, GasReviewRequest, gas_review_decision
import database
import gas_review
import presales_agent

MODEL = os.getenv('GAS_TEST_MODEL')


@unittest.skipUnless(MODEL, 'Set GAS_TEST_MODEL to the local MiniLM directory')
class AgentV5Tests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        import gas_rag
        self.dir = Path(self.tmp.name)
        self.index = self.dir/'gas_v4.sqlite'
        gas_rag.build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],self.index,Path(MODEL))
        self.enterContext(patch.dict(os.environ,WHATSAPP_GAS_V5_MODEL=MODEL))
        self.enterContext(patch('gas_agent.get_data_dir',return_value=self.dir))
        self.remote = self.enterContext(patch('presales_agent._step',side_effect=AssertionError))
        self.cid = self.customer('DEMO-1')
        self.other = self.customer('DEMO-2')
        self.conn = database.get_connection()

    def tearDown(self):
        try:
            self.remote.assert_not_called()
            self.assertFalse(self.conn.execute("SELECT 1 FROM conversations WHERE direction='outbound' AND send_kind!='manual'").fetchone())
        finally:
            super().tearDown()

    def customer(self, name):
        cid = self.add_customer(name)
        database.set_customer_ai_pause(cid,datetime.now()+timedelta(hours=1))
        return cid

    def ask(self, msg, cid=None):
        cid = cid or self.cid
        mid = database.save_message(cid,'inbound',msg)
        reply = asyncio.run(agent_draft(cid,mid))
        self.assertEqual(reply.status_code,200)
        return json.loads(reply.body)

    def decide(self, item, decision='approve', cid=None):
        req = GasReviewRequest(token=item['review_token'],decision=decision)
        response = asyncio.run(gas_review_decision(cid or self.cid,item['inbound_id'],req))
        return json.loads(response.body)

    def manual(self, item, status='sent', edited=None):
        reply = self.decide(item)
        self.assertEqual(reply['draft'],item['draft'])
        database.save_message(self.cid,'outbound',edited or reply['draft'],status=status,send_kind='manual')

    def order(self, cid, ref, status):
        with database.db_write() as db:
            db.execute('INSERT INTO orders(customer_id,order_no,status,notes) VALUES(?,?,?,?)',
                       (cid,ref,status,'INTERNAL'))

    def test_collect_correct_and_follow_up(self):
        a = self.ask('给我推荐一台沼气机组')
        self.assertEqual(a['action'],'clarify')
        self.manual(a)
        b = self.ask('150千瓦，连续运行，60Hz')
        self.assertEqual(b['context']['model'],'BG-180')
        self.manual(b)
        c = self.ask('改成50Hz')
        self.assertIn('BG-320',c['draft'])
        self.assertIn('频率 60 Hz → 50 Hz',c['changes'])
        self.manual(c)
        d = self.ask('那它的电压呢？')
        self.assertIn('400 V',d['draft'])
        self.assertEqual(d['sources'][0]['code'],'BG-320')

    def test_english_reopen_db(self):
        self.manual(self.ask('recommend 100 kW on natural gas'))
        database.close_db()
        self.conn = database.get_connection()
        r = self.ask('continuous 50 Hz')
        self.assertIn('NG-125',r['draft'])

    def test_new_project(self):
        self.manual(self.ask('天然气120千瓦选型'))
        r = self.ask('新项目，沼气，连续运行')
        self.assertNotIn('power',r['context'])
        self.assertIn('功率',r['draft'])

    def test_no_confirmation_no_carry_over(self):
        for status, edited in [('unknown',None),('failed',None),('sent','Different message')]:
            self.manual(self.ask('新项目，天然气120千瓦选型'),status,edited)
            r = self.ask('常用')
            self.assertEqual(r['context'],{'duty':'Continuous'})
            self.manual(r)

    def test_expired_memory(self):
        self.manual(self.ask('天然气120千瓦选型'))
        with patch('gas_review.time.time',return_value=9999999999):
            self.assertEqual(gas_review.memory(self.cid),{})

    def test_different_contact(self):
        self.manual(self.ask('天然气120千瓦选型'))
        r = self.ask('常用',self.other)
        self.assertNotIn('power',r['context'])

    def test_unique_mixed(self):
        self.order(self.other,'OTHER','delivered')
        self.order(self.cid,'OWN','processing')
        r = self.ask('NG-210S voltage and my order status?')
        self.assertEqual(r['action'],'mixed')
        self.assertIn('480 V',r['draft'])
        self.assertIn('processing',r['draft'])
        self.assertNotIn('delivered',str(r))
        self.assertNotIn('INTERNAL',str(r))
        self.assertEqual(len(r['sources']),2)

    def test_missing_or_multiple_orders(self):
        self.order(self.other,'OTHER','shipped')
        self.assertEqual(self.ask('订单状态')['action'],'handoff')
        self.order(self.cid,'ONE','pending')
        self.order(self.cid,'TWO','shipped')
        self.assertFalse(self.ask('订单状态')['draft'])

    def test_approval_rechecks_order(self):
        self.order(self.cid,'OWN','pending')
        a = self.ask('我的订单发货了吗？')
        self.assertIn('待确认',a['draft'])
        with database.db_write() as db:
            db.execute("UPDATE orders SET status='shipped'")
        self.assertIn('error',self.decide(a))

    def test_reject_and_supersede(self):
        a = self.ask('NG-125 voltage?')
        b = presales_agent.preview(self.cid,a['inbound_id'])
        self.assertIn('error',self.decide(a))
        self.assertEqual(self.decide(b,'reject')['draft'],'')
        self.assertIn('error',self.decide(b))
        self.assertFalse(self.outbound_rows(self.cid))

    def test_stale_contact_or_expired(self):
        a = self.ask('NG-125 voltage?')
        with patch('gas_review.time.time',return_value=9999999999):
            self.assertIn('error',self.decide(a))
        self.assertIn('error',self.decide(a,cid=self.other))
        database.save_message(self.cid,'inbound','No')
        self.assertIn('error',self.decide(a))

    def test_takeover_expired(self):
        a = self.ask('NG-125 voltage?')
        database.set_customer_ai_pause(self.cid,None)
        self.assertIn('error',self.decide(a))

    def test_atomic_review(self):
        a = self.ask('NG-125 voltage?')
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(self.decide,[a,a]))
        self.assertEqual(sum(r.get('decision')=='approve' for r in responses),1)
        self.assertFalse(self.outbound_rows(self.cid))
        audit = database.get_customer_decisions(self.cid)
        self.assertNotIn(a['review_token'],str(audit))
        self.assertNotIn('NG-125',str(audit))

    def test_removed_catalog(self):
        a = self.ask('NG-125 voltage?')
        self.index.rename(self.dir/'archived')
        self.assertIn('error',self.decide(a))

    def test_policy(self):
        for n,msg in enumerate(['请报价','stop','order #441 status','请转人工','cancel order',
                                '100kW 或 200kW 沼气常用', '海拔2500米，天然气200千瓦常用',
                                'NG-125 和 NG-210 的频率','NG-999 voltage?','150kW 备用 天然气 480V']):
            with self.subTest(msg=msg):
                r = self.ask(msg,self.customer(f'X-{n}'))
                self.assertEqual((r['action'],r['draft'],r['review_token']),('handoff','',None))

    def test_clarify_and_resolve_missing_model(self):
        a = self.ask('电压是多少？')
        self.assertEqual(a['action'],'clarify')
        self.manual(a)
        b = self.ask('NG-210S')
        self.assertIn('480 V',b['draft'])

    def test_conflicting_condition(self):
        self.manual(self.ask('沼气选型120kW'))
        self.assertEqual(self.ask('天然气')["action"],'handoff')

    def test_french_weight(self):
        self.assertIn('2900 kg',self.ask('Le NG-210 pèse combien à vide ?')['draft'])

    def test_missing_tenant_config_blocks_global_fallback(self):
        import tenancy
        a = self.ask('NG-125 voltage?')
        token = tenancy.set_current(tenancy.Tenant('B','b@example.invalid',self.dir/'missing'))
        try:
            self.assertIn('error',presales_agent.preview(self.cid,a['inbound_id']))
            self.assertIn('error',self.decide(a))
        finally:
            tenancy.reset_current(token)

    def test_tenant_same_customer_and_message_ids(self):
        import tenancy
        a = self.ask('NG-125 voltage?')
        folder = self.dir/'tenantB'
        folder.mkdir()
        (folder/'config.yaml').write_text('database:\n  path: local.db\n',encoding='utf8')
        token = tenancy.set_current(tenancy.Tenant('B','b@example.invalid',folder))
        try:
            cid = self.customer('TENANT-B')
            self.assertEqual(cid,self.cid)
            b = self.ask('推荐150千瓦机组',cid)
            self.assertEqual(a['inbound_id'],b['inbound_id'])
            self.assertIn('error',self.decide(a))
            self.assertEqual(self.decide(b)['decision'],'approve')
        finally:
            tenancy.reset_current(token)
        self.assertEqual(self.decide(a)['decision'],'approve')
