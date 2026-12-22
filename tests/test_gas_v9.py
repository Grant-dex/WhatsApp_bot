"""V9 synthetic regression. No network requests or model credentials."""
import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from test_reliability import ReliabilityTestCase
import database as db
import gas_tasks
from gas_review import STALE
from message_router import handle_incoming_message

MODEL=os.getenv('GAS_TEST_MODEL')


@unittest.skipUnless(MODEL and importlib.util.find_spec('mcp') and importlib.util.find_spec('langgraph'),
                     'Set GAS_TEST_MODEL and install V7 dependencies')
class ConversationTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        import gas_v9
        from gas_rag import build
        self.v9=gas_v9
        self.enterContext(patch.dict(os.environ,GAS_V8='1',GAS_V9='1',GAS_V8_FLASH='0',
            WHATSAPP_BOT_DATA_DIR=self.tmp.name,WHATSAPP_GAS_V5_MODEL=MODEL))
        build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],Path(self.tmp.name)/'gas_v4.sqlite',Path(MODEL))
        self.cid=self.add_customer('SIM9')

    def ask(self,text):
        r=asyncio.run(handle_incoming_message('SIM9',text,os.urandom(9).hex()))
        self.assertEqual(r['reason'],'agent_review_only')
        gas_tasks.tick()
        row=gas_tasks.workspace()['rows'][0]
        self.assertEqual(row['mid'],r['conversation_id'])
        return row

    def approve(self,row):
        return gas_tasks.review(self.cid,row['mid'],row['trace'],'approve')

    def test_social_uses_no_prior_or_cloud_or_followup(self):
        self.ask('沼气 150 kW')
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as llm,patch('gas_project.prior') as prior:
            for msg in ('你好','谢谢！','收到','hey','Thanks!','hola','Bonjour','مرحبا','oi','Hallo'):
                r=self.ask(msg)
                self.assertEqual(r['result']['action'],'social')
                self.assertEqual(r['result']['context'],{})
                self.assertNotIn('150',self.approve(r)['draft'])
                self.assertEqual(gas_tasks.workspace()['rows'][0]['state'],'approve')
                self.assertEqual(r['memory']['power']['value'],'150 kW')
            llm.assert_not_called()
            prior.assert_not_called()
        self.assertFalse(self.outbound_rows(self.cid))

    def test_not_a_greeting(self):
        r=self.ask('你好，请问 BG-180 的电压是多少？')
        self.assertIn('440 V',r['result']['draft'])
        self.assertEqual(r['result']['action'],'answer')

    def test_no_contact_or_commercial_or_order_to_cloud(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as llm:
            for msg in ('Hello, please quote 120kW','你好，不要联系我','test@example.com','我的订单发货了吗？',
                        'Do you take escrow for the trial order?', '150 kW 什么价？','precio para 150 kW?'):
                self.assertEqual(self.ask(msg)['state'],'handoff')
            llm.assert_not_called()

    def test_project_switch_and_reset(self):
        self.ask('天然气，120千瓦')
        self.assertEqual(self.ask('新项目：农场')['memory'],{})
        self.ask('沼气，150千瓦')
        db.close_db()
        self.assertEqual(self.ask('切换项目：默认项目')['memory']['power']['value'],'120 kW')
        self.assertEqual(self.ask('切换项目：农场')['memory']['power']['value'],'150 kW')
        self.assertEqual(self.ask('新项目：农场')['memory']['power']['value'],'150 kW')
        self.assertEqual(self.ask('切换项目：未知')['project'],'农场')
        self.assertEqual(self.ask('清空需求')['memory'],{})
        self.assertEqual(self.ask('切换项目：默认项目')['memory']['fuel']['value'],'Natural gas')

    def test_semantic_tool_choice_and_replay(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request',side_effect=[
            '{"intent":"voltage","context":"fresh"}','BG-180 的电压为 440 V。']) as llm:
            r=self.ask('BG-180 多少伏？')
            self.assertEqual(r['result']['strategy'],'flash')
            self.assertIn('mcp_lookup_spec',r['result']['tools'])
            self.assertIn('440 V',self.approve(r)['draft'])
            self.assertEqual(llm.call_count,2)
            self.assertEqual(self.approve(r),STALE)

    def test_pronoun_resolves_explicit_customer_code_only(self):
        self.assertIn('440 V',self.ask('BG-180 多少伏？')['result']['draft'])
        db.close_db()
        r=self.ask('那它的频率呢？')
        self.assertIn('60 Hz',r['result']['draft'])
        self.assertIn('440 V',self.ask('那它的电压呢？')['result']['draft'])
        self.ask('新项目：工厂')
        self.assertNotIn('BG-180',self.ask('那它的频率呢？')['result']['draft'])

    def test_invalid_model_choice_falls_back_without_side_effect(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request',side_effect=[
            '{"intent":"send","context":"continue","cid":3}',TimeoutError()]):
            r=self.ask('120 kW natural gas')
            self.assertEqual(r['result']['strategy'],'fallback')
            self.assertIn('duty',self.approve(r)['draft'])
            self.assertFalse(self.outbound_rows(self.cid))

    def test_history_order_paging_and_isolation(self):
        for i in range(21):
            db.save_message(self.cid,'inbound',f'old {i}')
        db.save_message(self.cid,'outbound','confirmed',status='sent',send_kind='manual')
        other=self.add_customer('SIM-other')
        db.save_message(other,'inbound','secret')
        r=self.ask('hello')
        db.close_db()
        page=self.v9.history(self.cid,r['mid']+1)
        self.assertTrue(page['more'])
        self.assertEqual(page['messages'][-1]['preview'],r['result']['draft'])
        self.assertNotIn('secret',str(page))
        first=self.v9.history(self.cid,page['messages'][0]['id'])
        self.assertEqual([m['content'] for m in first['messages']],['old 0','old 1','old 2'])

    def test_history_prompt_only_contains_typed_signals(self):
        self.ask('沼气 150 kW')
        self.ask('test@example.com')
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request',side_effect=[
            '{"intent":"select_set","context":"continue"}','请问是持续用电还是备用？']) as llm:
            r=self.ask('频率是 60 Hz')
            self.assertNotIn('example.com',str(llm.call_args_list))
            self.assertIn('150 kW',str(llm.call_args_list[0]))
            self.assertEqual(r['memory']['frequency']['value'],'60 Hz')

    def test_regenerate_keeps_one_turn_and_preview(self):
        from presales_agent import preview
        r=self.ask('你好')
        with db.db_write() as tx:
            tx.execute("UPDATE gas_turns SET preview='old' WHERE mid=?",(r['mid'],))
        preview(self.cid,r['mid'])
        rows=self.v9.history(self.cid,r['mid']+1)['messages']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['preview'],r['result']['draft'])

    def test_explicit_voltage_beats_generic_consult_and_incomplete_wording(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request',side_effect=[
            '{"intent":"consult","context":"fresh"}','BG-180 电压待核对。']):
            r=self.ask('BG-180 多少伏？')
            self.assertIn('440 V',r['result']['draft'])
            self.assertNotIn('writer',r['result'])
            self.assertIn('440 V',self.approve(r)['draft'])

    def test_budget_freight_parts_and_reset_stay_local(self):
        self.ask('120 kW natural gas')
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as llm:
            for text in ('请做一份 250 kW 的预算', 'Was kostet das Aggregat?',
                         'Need gross weight for freight', '麻烦重发备件清单'):
                row=self.ask(text)
                self.assertEqual(row['state'],'handoff')
                self.assertEqual(row['memory']['power']['value'],'120 kW')
            cleared=self.ask('清空需求')
            self.assertEqual(cleared['memory'],{})
            self.assertEqual(cleared['state'],'noted')
            llm.assert_not_called()
