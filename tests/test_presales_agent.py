"""Offline tests for tool selection, evidence and the human-review boundary."""
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_reliability import ReliabilityTestCase

import bot_state
import database
import presales_agent as agent
from admin_api import agent_draft
from spec_search import search_specs

SEARCH = {"action": "search_specs"}
ORDER = {"action": "order_status"}
DRAFT = {"action": "draft", "text": "The rated frequency is 50 Hz.", "sources": ["D1@0"]}


class PresalesTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        self.db = database.get_connection()
        self.cid = self.add_customer("+15550001000")
        self.other = self.add_customer("+15550002000")
        self.pause()
        self.doc("GX-120", "Rated frequency: 50 Hz.")
        self.request_log = []

    def pause(self):
        database.set_customer_ai_pause(self.cid, datetime.now() + timedelta(hours=1))

    def doc(self, title, body):
        self.db.execute("INSERT INTO product_docs(title,content) VALUES(?,?)", (title, body))
        self.db.commit()

    def inbound(self, text="GX-120 frequency?", kind="text"):
        return database.save_message(self.cid, "inbound", text, status="received", message_type=kind)

    def order(self, cid, number="ONE", status="shipped"):
        self.db.execute("INSERT INTO orders(customer_id,order_no,status,notes) VALUES(?,?,?,?)",
                        (cid, number, status, "private margin"))
        self.db.commit()

    def model(self, *actions):
        # Exercise the actual SDK request and JSON decoding, with no network.
        responses = iter(actions)

        def handler(req):
            self.request_log.append(json.loads(req.content))
            action = next(responses)
            return httpx.Response(200, json={
                "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "fake",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": json.dumps(action)}}]})

        client = OpenAI(api_key="offline", base_url="https://example.invalid",
                        http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.addCleanup(client.close)
        return patch.object(agent, "_get_client", return_value=client)

    def test_real_sdk_mock_transport_cited_draft_no_send_and_minimal_audit(self):
        mid = self.inbound()
        with self.model(SEARCH, DRAFT):
            response = asyncio.run(agent_draft(self.cid, mid))
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.body)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["draft"], DRAFT["text"])
        self.assertEqual(result["sources"][0]["title"], "GX-120")
        self.assertIn("50 Hz", self.request_log[1]["messages"][-1]["content"])
        self.assertNotIn("+1555", str(self.request_log))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 1)
        log = database.get_customer_decisions(self.cid)[0]
        self.assertEqual(json.loads(log["context"])["sources"], ["D1@0"])
        self.assertNotIn("50 Hz", str(log))

    def test_two_tools_select_only_current_customers_order(self):
        self.order(self.other, "OTHER", "cancelled")
        self.order(self.cid)
        self.inbound("GX-120 的频率是多少？")
        mid = self.inbound("我的订单发货了吗？")
        with self.model(ORDER, SEARCH, dict(DRAFT, sources=["O2", "D1@0"], text="频率为 50 Hz。订单已发货。")):
            actual = agent.preview(self.cid, mid)
        self.assertEqual(actual["status"], "review")
        self.assertEqual(actual["tools"], ["order_status", "search_specs"])
        self.assertEqual(len(self.request_log), 3)
        self.assertNotIn("private margin", str(self.request_log))
        self.assertNotIn("cancelled", str(self.request_log))

    def test_unknown_model_and_wrong_field_do_not_fall_back(self):
        self.assertFalse(search_specs("GX-120 voltage?"))
        self.assertFalse(search_specs("GX-1200 frequency?", "GX-120"))
        with self.model(SEARCH):
            result = agent.preview(self.cid, self.inbound("GX999 频率"))
        self.assertEqual(result["status"], "handoff")
        self.assertEqual(len(self.request_log), 1)

    def test_long_documents_cross_language_edits_and_deletions(self):
        self.doc("GX-320", "X" * 14100 + " 额定频率 60 Hz。")
        refs = search_specs("GX320 frequency?")
        self.assertIn("60 Hz", refs[0]["text"])
        self.assertLessEqual(len(refs[0]["text"]), 560)
        self.db.execute("UPDATE product_docs SET content='power 90 kW' WHERE id=2")
        self.assertFalse(search_specs("GX-320 frequency?"))
        self.db.execute("DELETE FROM product_docs WHERE id=2")
        self.assertFalse(search_specs("GX320 power?"))

    def test_unrelated_orders_and_overbroad_selection(self):
        self.order(self.other)
        self.assertFalse(agent._order_status(self.cid))
        self.order(self.cid, "SECOND")
        self.order(self.cid, "THIRD")
        self.assertFalse(agent._order_status(self.cid))
        with self.model(ORDER):
            self.assertEqual(agent.preview(self.cid, self.inbound())["status"], "handoff")

    def test_price_opt_out_and_empty_are_local_handoffs(self):
        with patch.object(agent, "_step") as model:
            for text in ("请报价", "How much?", "stop", "order #123 shipped?", " ", "X" * 2001):
                self.assertEqual(agent.plan_draft(self.cid, text)["status"], "handoff")
            model.assert_not_called()

    def test_invalid_actions_and_unsupported_claims_are_blocked(self):
        mid = self.inbound()
        for actions in [
            ({"action": "send"},), (dict(ORDER, customer_id=self.other),),
            (DRAFT,), (SEARCH, SEARCH), (SEARCH, dict(DRAFT, sources=["D88@1"])),
            (SEARCH, dict(DRAFT, text="It is 72 Hz.")), (SEARCH, dict(DRAFT, text="price 50")),
            (SEARCH, dict(DRAFT, text="The voltage is 50 V.")),
        ]:
            with self.subTest(actions=actions), self.model(*actions):
                result = agent.preview(self.cid, mid)
                self.assertEqual(result["status"], "handoff")
                self.assertFalse(result["draft"])

    def test_missing_key_or_timeout_has_no_customer_facing_fallback(self):
        for error in (RuntimeError("no key"), TimeoutError("timeout")):
            with patch.object(agent, "_get_client", side_effect=error):
                self.assertFalse(agent.preview(self.cid, self.inbound())["draft"])

    def test_require_human_mode_and_active_contact(self):
        mid = self.inbound()
        database.set_customer_ai_pause(self.cid, None)
        with patch.object(agent, "_step") as model:
            self.assertIn("error", agent.preview(self.cid, mid))
            bot_state.set_paused(True)
            self.db.execute("UPDATE customers SET status='opted_out' WHERE id=?", (self.cid,))
            self.assertIn("error", agent.preview(self.cid, mid))
            model.assert_not_called()

    def test_stale_wrong_contact_and_media(self):
        mid = self.inbound()
        self.assertIn("error", agent.preview(self.other, mid))
        next_id = self.inbound("new")
        self.assertIn("error", agent.preview(self.cid, mid))
        with patch.object(agent, "plan_draft", side_effect=lambda *_: self.inbound("extra question")):
            self.assertIn("error", agent.preview(self.cid, next_id))
        self.assertIn("error", agent.preview(self.cid, self.inbound("img", "image")))

    def test_global_pause_allows_explicit_draft(self):
        database.set_customer_ai_pause(self.cid, None)
        bot_state.set_paused(True)
        with self.model(SEARCH, DRAFT):
            self.assertEqual(agent.preview(self.cid, self.inbound())["status"], "review")

    def test_takeover_blocks_real_schedule_lookup(self):
        import send_service
        sid = self.add_schedule(self.cid)
        with patch.object(send_service, "_message_for_target", return_value="stub"), \
                patch.object(send_service, "send_message", return_value={"status": "sent"}) as send:
            result = asyncio.run(send_service.send_followup_now(sid))
            self.assertEqual(result.get("reason"), "human_takeover")
            send.assert_not_called()

    def test_takeover_during_generation_does_not_queue_instant_reply(self):
        import message_router
        database.set_customer_ai_pause(self.cid, None)
        with patch.object(message_router, "generate_reply", side_effect=lambda *_: self.pause() or "draft"), \
                patch.object(message_router, "extract_and_store_memory"):
            result = asyncio.run(message_router.handle_incoming_message("+15550001000", "power?", "MSG"))
            self.assertEqual(result.get("reason"), "human_takeover")
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 1)
