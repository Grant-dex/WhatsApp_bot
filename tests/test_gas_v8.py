"""Synthetic only. No external model credentials or WhatsApp session required."""
import asyncio
from datetime import datetime,timedelta
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from test_reliability import ReliabilityTestCase
import bot_state
import database as db
import gas_tasks
from gas_review import STALE
from message_router import handle_incoming_message
from send_service import send_followup_now

MODEL=os.getenv('GAS_TEST_MODEL')


@unittest.skipUnless(MODEL and importlib.util.find_spec('mcp') and importlib.util.find_spec('langgraph'),
                     'Set GAS_TEST_MODEL and install V7 dependencies')
class WorkbenchTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        import gas_v8
        from gas_rag import build
        self.v8=gas_v8
        self.enterContext(patch.dict(os.environ,GAS_V8='1',GAS_V8_MODEL_PLAN='0',GAS_V7_PROMPT='off',
                       WHATSAPP_BOT_DATA_DIR=self.tmp.name,WHATSAPP_GAS_V5_MODEL=MODEL))
        self.index=Path(self.tmp.name)/'gas_v4.sqlite'
        build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],self.index,Path(MODEL))
        self.cid=self.add_customer('SIM8')
        bot_state.set_proactive_followups_enabled(True)

    def receive(self,q):
        r=asyncio.run(handle_incoming_message('SIM8',q))
        self.assertEqual(r['reason'],'agent_review_only')
        self.assertEqual(r['action'],'ignore')
        gas_tasks.tick()
        return gas_tasks.workspace()['rows'][0]

    def confirmed(self,status='sent'):
        r=self.receive('Need 120 kW natural gas')
        args=(self.cid,r['mid'],r['trace'],'approve')
        value=gas_tasks.review(*args)
        self.assertEqual(gas_tasks.review(*args),STALE)
        self.assertFalse(self.outbound_rows(self.cid))
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'waiting')
        mid=db.save_message(self.cid,'outbound',value['draft'],status=status,send_kind='manual')
        with db.db_write() as tx:
            tx.execute('UPDATE conversations SET sent_at=? WHERE id=?',
                       ((datetime.now()-timedelta(hours=49)).isoformat(),mid))
        return r['trace']

    def test_live_stdio_plan_and_replay(self):
        r=self.receive('150kW biogas continuous 60 Hz')
        v=r['result']
        self.assertEqual([s['tool'] for s in v['events']],['select_set','lookup_spec','wiki'])
        self.assertEqual(v['wiki']['facts']['Voltage'],'440 V')
        self.assertIn('BG-320',v['wiki']['related'])
        self.assertNotIn('review_token',r)
        self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve')['draft'],v['draft'])
        self.assertFalse(self.outbound_rows(self.cid))

    def test_follow_due_once(self):
        trace=self.confirmed()
        from scheduler import check_followups
        self.assertTrue(asyncio.run(check_followups())['review_only'])
        r=gas_tasks.workspace()['rows'][0]
        self.assertEqual(r['state'],'due')
        self.assertIn('duty',r['follow'])
        self.assertEqual(gas_tasks.follow_decision(self.cid,trace,True)['draft'],r['follow'])
        self.assertEqual(gas_tasks.follow_decision(self.cid,trace,True),STALE)
        self.assertEqual(len(self.outbound_rows(self.cid)),1)

    def test_follow_stopped_after_inbound(self):
        trace=self.confirmed()
        gas_tasks.tick()
        db.save_message(self.cid,'inbound','Do not contact me')
        self.assertEqual(gas_tasks.follow_decision(self.cid,trace,True),STALE)
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'cancelled')

    def test_pause_optout_and_switch(self):
        trace=self.confirmed()
        bot_state.set_paused(True)
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'scheduled')
        bot_state.set_paused(False)
        bot_state.set_proactive_followups_enabled(False)
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'scheduled')
        bot_state.set_proactive_followups_enabled(True)
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'due')
        with db.db_write() as tx:
            tx.execute("UPDATE customers SET status='opted_out' WHERE id=?",(self.cid,))
        self.assertEqual(gas_tasks.follow_decision(self.cid,trace,True),STALE)

    def test_unknown_never_due(self):
        self.confirmed('unknown')
        self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'cancelled')

    def test_conflict_aborts(self):
        r=self.v8.run(self.cid,'NG-210 voltage?',{},call=lambda *a:dict(action='answer',sources=[]))
        self.assertFalse(r['draft'])
        self.assertEqual(r['events'][-1]['outcome'],'stop')

    def test_retry_stops(self):
        def fail(*args):
            raise TimeoutError()
        r=self.v8.run(self.cid,'NG-210 voltage?',{},call=fail)
        self.assertEqual([e['outcome'] for e in r['events']],['retry','stop'])
        self.assertFalse(r['draft'])

    def test_model_can_replan_after_observation(self):
        with patch.dict(os.environ,GAS_V8_MODEL_PLAN='1'),patch.object(self.v8,'next_step',side_effect=['wiki','handoff']) as choose:
            r=self.v8.run(self.cid,'NG-210 voltage?',{},call=lambda *a:self.fail('unexpected call'))
        self.assertEqual(choose.call_args.args[1][0]['tool'],'wiki')
        self.assertEqual(r['action'],'handoff')

    def test_old_task_and_wrong_customer(self):
        r=self.receive('120kW')
        self.assertEqual(gas_tasks.review(self.cid+1,r['mid'],r['trace'],'approve'),STALE)
        self.receive('please quote')
        self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'),STALE)
        self.assertFalse(self.outbound_rows(self.cid))

    def test_no_automatic_legacy_send(self):
        self.assertEqual(asyncio.run(send_followup_now(11))['reason'],'agent_review_only')

    def test_order_updated_before_review(self):
        with db.db_write() as tx:
            tx.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,'DEMO','processing')",(self.cid,))
        r=self.receive('Has my order shipped?')
        self.assertIn('processing',r['result']['draft'])
        with db.db_write() as tx:
            tx.execute("UPDATE orders SET status='shipped'")
        self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'),STALE)

    def test_durable_requirements_survive_edited_reply_and_restart(self):
        first=self.receive('120 kW natural gas')
        self.assertEqual(first['memory']['power']['source'],first['mid'])
        db.save_message(self.cid,'outbound','Could you confirm duty?',status='sent',send_kind='manual')
        db.close_db()
        second=self.receive('Continuous, 50 Hz')
        self.assertEqual(second['result']['context']['model'],'NG-125')
        self.assertEqual(second['memory']['fuel']['source'],first['mid'])
        self.assertNotIn('model',second['memory'])
        self.assertIn('draft',gas_tasks.review(self.cid,second['mid'],second['trace'],'approve'))

    def test_memory_change_reset_and_isolation(self):
        from gas_project import read
        self.receive('天然气，120千瓦')
        cid=self.add_customer('OTHER8')
        self.assertFalse(read(db.get_connection(),cid))
        db.save_message(self.cid,'outbound','收到',status='sent',send_kind='manual')
        change=self.receive('功率改成150千瓦')
        self.assertEqual(change['memory']['power']['value'],'150 kW')
        db.save_message(self.cid,'outbound','了解',status='sent',send_kind='manual')
        reset=self.receive('新项目，只知道气源是沼气')
        self.assertEqual(set(reset['memory']),{'fuel'})
        self.assertEqual(reset['memory']['fuel']['value'],'Biogas')

    def test_unconfirmed_conflict_keeps_original(self):
        self.receive('天然气，120千瓦')
        db.save_message(self.cid,'outbound','好的',status='sent',send_kind='manual')
        r=self.receive('沼气')
        self.assertEqual(r['result']['action'],'handoff')
        self.assertEqual(r['memory']['fuel']['value'],'Natural gas')

    def test_no_reply_required_to_correct_and_clear(self):
        self.receive('天然气，120千瓦')
        r=self.receive('改成150千瓦')
        self.assertEqual(r['memory']['power']['value'],'150 kW')
        self.assertEqual(r['result']['context']['fuel'],'Natural gas')
        r=self.receive('清空需求')
        self.assertEqual(r['memory'],{})
        self.assertNotIn('fuel',r['result']['context'])
        self.assertFalse(self.outbound_rows(self.cid))

    def test_missing_model_never_reverts_to_auto_send(self):
        with patch.dict(os.environ,WHATSAPP_GAS_V5_MODEL=''):
            result=asyncio.run(handle_incoming_message('SIM8','120 kW'))
            self.assertEqual(result['action'],'ignore')
            self.assertFalse(self.outbound_rows(self.cid))
