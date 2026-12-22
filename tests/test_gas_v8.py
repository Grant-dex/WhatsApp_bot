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

    def test_megawatt_options_are_reviewed_and_bound_to_catalog(self):
        row=self.receive('客户需要燃气机 1mw，你分析有什么方案')
        v=row['result']
        self.assertEqual(v['context'],{'power':'1 MW'})
        self.assertEqual(row['state'],'review')
        for phrase in ('1000 kW','单机方案','多机并联','400 kW','天然气','备用'):
            self.assertIn(phrase,v['draft'])
        self.assertLess(v['draft'].index('单机方案'),v['draft'].index('现场用的是'))
        self.assertEqual(v['sources'][0]['code'],'NG-400')
        self.assertNotIn('单机方案',gas_tasks.follow_text(v))
        self.assertEqual(gas_tasks.review(self.cid,row['mid'],row['trace'],'approve')['draft'],v['draft'])
        self.assertFalse(self.outbound_rows(self.cid))

    def test_megawatt_no_match_keeps_facts_and_hands_off(self):
        self.receive('Need 1 MW of natural gas generation')
        r=self.receive('continuous, 50 Hz')
        self.assertEqual(r['state'],'handoff')
        self.assertTrue(r['result']['unmatched'])
        self.assertIn('peak loads',r['result']['suggestion'])
        self.assertFalse(r['result']['draft'])
        self.assertEqual(r['memory']['duty']['value'],'Continuous')
        self.assertEqual(r['memory']['power']['value'],'1 MW')
        self.assertFalse(self.outbound_rows(self.cid))

    def test_advice_never_overrides_price_or_conflicts(self):
        for q in ('1 MW 最终报价','1MW 并机要几台','0 MW 燃气发电'):
            v=self.v8.run(self.cid,q,{})
            self.assertFalse(v['draft'])
            self.assertEqual(v['status'],'handoff')
        v=self.v8.run(self.cid,'1 MW natural gas',{})
        self.assertIn('Multiple sets',v['draft'])
        self.assertNotIn('another fuel',v['draft'])
        self.assertNotIn('400 kW',self.v8.run(self.cid,'100kW',{})['draft'])

    def test_flash_approval_preserves_wording_no_second_call(self):
        import gas_flash
        msg='需要 1 MW，可评估更大单机或多机并联。请问现场使用什么气源？'
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch.object(gas_flash,'request',return_value=msg) as ask:
            r=self.receive('客户需要燃气机 1mw，你分析有什么方案')
            self.assertEqual(r['result']['writer'],'deepseek-flash')
            self.assertEqual(r['result']['draft'],msg)
            self.assertNotIn('SIM8',str(ask.call_args))
            self.assertNotIn('1000 kW',str(ask.call_args))
            self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve')['draft'],msg)
            ask.assert_called_once()
            self.assertFalse(self.outbound_rows(self.cid))

    def test_flash_unverified_or_timeout_falls_back(self):
        import gas_flash
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch.object(gas_flash,'request',side_effect=[
                '推荐 NG-999，额定功率 999 kW。',gas_flash.httpx.ReadTimeout('test')]):
            for msg in ['需要1MW','新项目 120 kW']:
                r=self.receive(msg)
                self.assertIn('flash_error',r['result'])
                self.assertNotIn('NG-999',r['result']['draft'])
                self.assertIn('draft',gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'))

    def test_flash_blocks_policy_contacts_and_order(self):
        import gas_flash
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch.object(gas_flash,'request') as ask:
            for msg in ('给我报价','我的订单发货了吗？','1 MW, email test@example.com'):
                self.receive(msg)
            ask.assert_not_called()

    def test_flash_unmatched_is_internal_only(self):
        import gas_flash
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch.object(gas_flash,'request',return_value='需要进一步核实机组选型，方便提供负荷曲线吗？'):
            r=self.receive('1 MW 天然气，连续运行，50 Hz')
            self.assertEqual(r['state'],'handoff')
            self.assertIn('负荷曲线',r['result']['suggestion'])
            self.assertFalse(r['result']['draft'])
            self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'),STALE)

    def test_flash_tampered_approval_rejected(self):
        import gas_flash
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch.object(gas_flash,'request',return_value='请确认工况。'):
            r=self.receive('1 MW')
            with db.db_write() as tx:
                tx.execute("UPDATE gas_tasks SET result=json_set(result,'$.draft','changed')")
            self.assertEqual(gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'),STALE)
