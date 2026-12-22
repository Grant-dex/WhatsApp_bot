"""V10 regression suite with a synthetic tenant and real directory reads."""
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
from message_router import handle_incoming_message

MODEL=os.getenv('GAS_TEST_MODEL')


@unittest.skipUnless(MODEL and importlib.util.find_spec('mcp') and importlib.util.find_spec('langgraph'),
                     'Set GAS_TEST_MODEL and install V7 dependencies')
class ProjectTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        from gas_rag import build
        self.enterContext(patch.dict(os.environ,GAS_V8='1',GAS_V9='1',GAS_V10='1',GAS_V8_FLASH='0',
            WHATSAPP_BOT_DATA_DIR=self.tmp.name,WHATSAPP_GAS_V5_MODEL=MODEL))
        build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],Path(self.tmp.name)/'gas_v4.sqlite',Path(MODEL))
        self.cid=self.add_customer('SIM10')

    def ask(self,text,phone='SIM10'):
        r=asyncio.run(handle_incoming_message(phone,text,os.urandom(9).hex()))
        self.assertEqual(r['reason'],'agent_review_only')
        gas_tasks.tick()
        desk=gas_tasks.workspace()
        self.assertTrue(desk['v10'])
        row=desk['rows'][0]
        self.assertEqual(row['mid'],r['conversation_id'])
        self.assertNotEqual(row['result'].get('reason'),'本地工具异常，请人工核对')
        return row

    def test_site_then_selection_and_replan(self):
        a=self.ask('海拔1800米，常用负荷100kW，峰值160kW，现场电压440V')
        self.assertEqual(a['memory']['peak']['value'],'160 kW')
        self.assertNotIn('power',a['memory'])
        self.assertEqual(a['result']['stage'],'补充需求')
        b=self.ask('沼气 150 kW 连续运行 60Hz')
        self.assertEqual(b['state'],'handoff')
        self.assertEqual(b['result']['stage'],'工程复核')
        self.assertIn('BG-180',b['result']['advice'])
        self.assertIn('mcp_lookup_spec',b['result']['tools'])
        self.assertIn('wiki',b['result']['tools'])
        self.assertFalse(b['result']['draft'])
        self.assertEqual(b['memory']['load']['source'],a['mid'])
        c=self.ask('现场电压改为 400 V')
        self.assertEqual(c['result']['stage'],'条件冲突')
        self.assertIn('compare_peers',c['result']['tools'])
        self.assertNotIn('suggestion',c['result'])
        self.assertFalse(self.outbound_rows(self.cid))

    def test_peak_exceeds_catalog_rating(self):
        v=self.ask('150 kW biogas continuous 60Hz altitude 800 m peak load 230 kW')['result']
        self.assertIn('超过目录额定功率',v['advice'])
        self.assertFalse(v['draft'])

    def test_preference_isolated_and_durable(self):
        self.ask('请用英文回复')
        self.ask('海拔1200米')
        self.ask('谢谢')
        db.close_db()
        self.assertFalse(self.ask('新项目：工厂')['memory'])
        self.ask('海拔30米')
        a=self.ask('切换项目：默认项目')['memory']
        self.assertEqual(a['language']['value'],'英语')
        self.assertEqual(a['altitude']['value'],'1200 m')
        self.assertEqual(self.ask('清空需求')['memory'],{})
        self.assertEqual(self.ask('切换项目：工厂')['memory']['altitude']['value'],'30 m')
        self.add_customer('SIM10B')
        self.assertEqual(self.ask('Hello','SIM10B')['memory'],{})

    def test_no_conflict_overwrite(self):
        self.ask('海拔1200米')
        for text in ['海拔1500米','海拔100米 海拔300米','常用负荷150kW 峰值100kW']:
            r=self.ask(text)
            self.assertEqual(r['memory']['altitude']['value'],'1200 m')
            self.assertNotIn('peak',r['memory'])
        self.assertEqual(self.ask('海拔改为1500米')['memory']['altitude']['value'],'1500 m')

    def test_multilingual_replay_and_clear(self):
        r=self.ask('Necesito 120 kW de gas natural')
        self.assertEqual(r['memory']['fuel']['value'],'Natural gas')
        self.assertEqual(r['memory']['stage']['value'],'补充需求')
        self.assertIn('draft',gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'))
        self.ask('清空需求')
        a=self.ask('١٥٠ كيلوواط غاز حيوي')
        self.assertEqual(a['memory']['power']['value'],'150 kW')
        self.assertEqual(a['memory']['fuel']['value'],'Biogas')

    def test_sales_triage_cannot_approve(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as cloud,patch('gas_v10.predict',return_value=('price_inquiry',.91)):
            r=self.ask('please quote 120kW')
            self.assertEqual(r['result']['queue'],'询价')
            self.assertFalse(r['result']['draft'])
            self.assertIn('error',gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'))
            self.assertEqual(self.ask('hello')['result']['action'],'social')
            self.ask('海拔 800 米')
            cloud.assert_not_called()

    def test_classifier_missing_or_uncertain(self):
        for value in [RuntimeError('missing'),('payment',.2)]:
            with patch('gas_v10.predict',side_effect=[value]):
                self.assertEqual(self.ask('please quote 120kW')['result']['queue'],'待人工分流')

    def test_catalog_and_no_match(self):
        self.ask('海拔 600 米')
        r=self.ask('1 MW 沼气 连续 50Hz')
        self.assertEqual(r['state'],'handoff')
        self.assertIn('没有匹配',r['result']['advice'])
        self.assertEqual(r['memory']['power']['value'],'1 MW')

    def test_multilingual_boundaries(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as cloud:
            for q in ['不想再收到你们的推广了','كم سعر مولد الغاز ٢٥٠ كيلوواط؟',
                      'Prix du groupe au gaz naturel','¿En cuánto sale el grupo de 350 kW?']:
                r=self.ask(q)
                self.assertEqual(r['state'],'handoff')
                self.assertFalse(r['result']['draft'])
            cloud.assert_not_called()

    def test_preference_passed_to_writer_and_approval_reuses_route(self):
        self.ask('请用英文回复')
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request',side_effect=[
                '{"intent":"select_set","context":"continue"}','Could you confirm your fuel type?']) as llm:
            r=self.ask('需要120千瓦')
            self.assertEqual(llm.call_args.args[0]['优先回复语言'],'英语')
            self.assertIn('draft',gas_tasks.review(self.cid,r['mid'],r['trace'],'approve'))
            self.assertEqual(llm.call_count,2)

    def test_contact_limits_override_routing(self):
        with patch.dict(os.environ,GAS_V8_FLASH='1'),patch('gas_flash.request') as cloud,patch('gas_v10.predict') as classifier:
            for q in ('Arrêtez vos relances, gardez le suivi de livraison.',
                      'No more marketing. Only shipping info please.',
                      '不要再发广告，订单进度可以保留。'):
                r=self.ask(q)
                self.assertEqual(r['result']['intent'],'联系意愿')
                self.assertEqual(r['state'],'handoff')
                self.assertFalse(r['result']['draft'])
            cloud.assert_not_called()
            classifier.assert_not_called()
