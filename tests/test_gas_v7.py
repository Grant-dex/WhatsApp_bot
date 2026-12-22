"""Function-calling tests with real SDK parsing and no paid requests."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'),str(ROOT/'tests')]
from test_reliability import ReliabilityTestCase
import database
import bot_state
import gas_monitor
import gas_review
import presales_agent


@unittest.skipUnless(importlib.util.find_spec('langgraph') and os.getenv('GAS_TEST_MODEL'),
                     'Install V7 dependencies and set GAS_TEST_MODEL')
class PlannerTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        import gas_v7
        import gas_rag
        self.planner = gas_v7
        self.cid = self.add_customer('TEST7')
        bot_state.set_paused(True)
        model = os.environ['GAS_TEST_MODEL']
        self.enterContext(patch.dict(os.environ,WHATSAPP_GAS_V5_MODEL=model,GAS_V7_PROMPT='b',
                                    GAS_V7_INPUT_USD_PER_M='1',GAS_V7_OUTPUT_USD_PER_M='2'))
        folder = Path(self.tmp.name)
        self.enterContext(patch('gas_agent.get_data_dir',return_value=folder))
        gas_rag.build([ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'],folder/'gas_v4.sqlite',Path(model))
        self.replies = []
        self.requests = []

        def mock(req):
            self.requests.append(json.loads(req.content))
            value = self.replies.pop(0)
            if value=='timeout':
                raise httpx.ReadTimeout('local timeout',request=req)
            if isinstance(value,int):
                return httpx.Response(value,json={'error':{'message':'local error'}})
            name, args = value if isinstance(value,tuple) else (value,{})
            call = dict(id='tool',type='function',function=dict(name=name,arguments=json.dumps(args)))
            return httpx.Response(200,json=dict(id='mock',object='chat.completion',model='demo',created=1,
                usage=dict(prompt_tokens=100,completion_tokens=10,total_tokens=110),
                choices=[dict(index=0,finish_reason='tool_calls',message=dict(
                    role='assistant',content=None,tool_calls=[call]))]))

        client = OpenAI(api_key='offline',base_url='https://example.invalid',
                        http_client=httpx.Client(transport=httpx.MockTransport(mock)))
        self.addCleanup(client.close)
        self.enterContext(patch('gas_v7._get_client',return_value=client))

    def preview(self,question):
        mid = database.save_message(self.cid,'inbound',question)
        return presales_agent.preview(self.cid,mid)

    def test_usage_redaction_and_replay(self):
        self.replies.append('voltage')
        r = self.preview('NG-210S voltage? test@example.invalid')
        self.assertIn('480 V',r['draft'])
        self.assertEqual(r['planner']['cost_usd'],.00012)
        self.assertEqual(r['planner']['route'],'voltage')
        self.assertNotIn('test@example.invalid',str(self.requests))
        self.assertEqual(self.requests[0]['tool_choice'],'required')
        self.assertEqual(set(t['function']['name'] for t in self.requests[0]['tools']),set(self.planner.ACTIONS))
        accepted = gas_review.decide(self.cid,r['inbound_id'],r['review_token'],'approve')
        self.assertEqual(accepted['draft'],r['draft'])
        self.assertEqual(len(self.requests),1)
        self.assertIn('llm_plan',str(gas_monitor.dashboard()))
        self.assertNotIn('example.invalid',str(gas_monitor.dashboard()))
        self.assertFalse(self.outbound_rows(self.cid))

    def test_no_model_before_policy(self):
        r = self.preview('Please quote NG-210')
        self.assertEqual(r['planner']['route'],'policy')
        self.assertFalse(self.requests)
        self.assertFalse(r['draft'])

    def test_unknown_function_no_side_effect(self):
        self.replies.append('send_message')
        r = self.preview('NG-210 voltage?')
        self.assertEqual(r['planner']['fallback'],'invalid')
        self.assertIn('400 V',r['draft'])
        self.assertFalse(self.outbound_rows(self.cid))

    def test_foreign_id_ignored(self):
        other = self.add_customer('OTHER')
        with database.db_write() as conn:
            conn.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,'delivered')",(other,'X'))
        self.replies.append(('order_status',{'customer_id':other}))
        r = self.preview('my order status?')
        self.assertEqual(r['planner']['fallback'],'invalid')
        self.assertEqual(r['action'],'handoff')
        self.assertNotIn('delivered',str(r))

    def test_timeout_then_success(self):
        self.replies.extend(['timeout','select_set'])
        r = self.preview('150kW biogas continuous 60 Hz')
        self.assertEqual(len(self.requests),2)
        self.assertEqual(r['action'],'candidate')
        self.assertIsNone(r['planner']['cost_usd'])

    def test_persistent_outage(self):
        self.replies.extend([429,503])
        r = self.preview('NG-210 voltage?')
        self.assertEqual(len(self.requests),2)
        self.assertEqual(r['planner']['fallback'],'unavailable')
        self.assertIn('400 V',r['draft'])

    def test_no_retry_on_bad_key(self):
        self.replies.append(401)
        r = self.preview('NG-210 voltage?')
        self.assertEqual(len(self.requests),1)
        self.assertEqual(r['planner']['route'],'rules')
        self.assertIsNone(r['planner']['cost_usd'])

    def test_wrong_field_rejected(self):
        self.replies.append('weight')
        r = self.preview('NG-210 voltage?')
        self.assertEqual(r['planner']['fallback'],'constraint')
        self.assertIn('400 V',r['draft'])

    def test_semantic_tool_selects_existing_fact(self):
        self.replies.append('weight')
        r = self.preview('NG-210 how many kilos without packing?')
        self.assertEqual(r['planner']['route'],'weight')
        self.assertIn('2900 kg',r['draft'])
        self.assertEqual(r['sources'][0]['field'],'Dry weight')

    def test_model_escalation(self):
        self.replies.append('handoff')
        r = self.preview('NG-210 voltage?')
        self.assertEqual(r['action'],'handoff')
        self.assertFalse(r['review_token'])

    def test_order_status_not_callable_without_request(self):
        self.replies.append('order_status')
        r = self.preview('NG-125 frequency?')
        self.assertEqual(r['planner']['route'],'rules')
        self.assertNotIn('order_status',r['tools'])

    def test_no_price_assumption(self):
        with patch.dict(os.environ,GAS_V7_INPUT_USD_PER_M=''):
            self.replies.append('frequency')
            r = self.preview('NG-125 frequency?')
            self.assertIsNone(r['planner']['cost_usd'])

    def test_no_field_without_customer_evidence(self):
        for q in ('NG-210S what colour is it?', 'BG-320 是哪家工厂生产的？',
                  'BG-180 几伏？','NG-125多少公斤？'):
            self.replies.append('power')
            r = self.preview(q)
            self.assertEqual(r['planner']['fallback'],'constraint')
            self.assertEqual(r['action'],'handoff')
            self.assertFalse(r['draft'])

    def test_gross_weight_is_not_dry_weight(self):
        self.replies.append('weight')
        r = self.preview('NG-210 gross kg?')
        self.assertEqual(r['action'],'handoff')
        self.assertFalse(r['review_token'])

    def test_duplicate_approval_does_not_invoke_model(self):
        self.replies.append('frequency')
        r = self.preview('NG-125 frequency?')
        args = (self.cid,r['inbound_id'],r['review_token'],'approve')
        self.assertEqual(gas_review.decide(*args)['draft'],r['draft'])
        self.assertEqual(gas_review.decide(*args),gas_review.STALE)
        self.assertEqual(len(self.requests),1)
