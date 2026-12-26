"""V12–V14：分级、跟进、成本、权限、备份。不联网，不需要模型。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from test_reliability import ReliabilityTestCase as _Base  # noqa: E402

import crm  # noqa: E402
import crm_service  # noqa: E402
import database as db  # noqa: E402
import llm_meter  # noqa: E402
import ops  # noqa: E402

NOW = datetime(2026, 12, 22, 12)


def msg(way, text, days=0.0, mid=None, **extra):
    return {"id": mid, "direction": "inbound" if way == "in" else "outbound", "content": text,
            "status": "received" if way == "in" else "sent", "sent_at": (NOW - timedelta(days=days)).isoformat(), **extra}


class GradingTests(unittest.TestCase):
    def test_eval_set_passes(self):
        report = ops.run_grading()
        self.assertTrue(report["passed"], report["misses"])
        self.assertEqual({k: v["total"] for k, v in report["splits"].items()}, {"dev": 24, "holdout": 24})

    def test_clear_request_beats_small_talk(self):
        clear = crm.evaluate([msg("in", "Need 150 kW biogas genset, 50 Hz, for our farm. Please quote.")], now=NOW)
        chat = crm.evaluate([msg("in", "hi friend") for _ in range(20)], now=NOW)
        self.assertEqual((clear["grade"], chat["grade"]), ("A", "C"))
        self.assertGreater(clear["score"], chat["score"] * 3)

    def test_later_value_replaces_earlier_and_keeps_source(self):
        facts = crm.extract_facts([msg("in", "150 kW, 60 Hz, 480V", mid=1), msg("in", "sorry, change to 50 Hz", mid=2)])
        self.assertEqual(facts["electrical"]["value"], "480V · 50 Hz")
        self.assertEqual((facts["electrical"]["source"], facts["power"]["source"]), (2, 1))

    def test_quantity_is_written_the_same_way(self):
        for text in ("要两台 200 千瓦沼气机组", "two units of 200 kW", "2x200kW"):
            self.assertEqual(crm.extract_facts([msg("in", text)])["quantity"]["value"], "2 台", text)

    def test_our_own_words_are_not_customer_needs(self):
        self.assertEqual(crm.extract_facts([msg("out", "We suggest 500 kW natural gas at 50 Hz")]), {})

    def test_stop_request_is_never_followed(self):
        r = crm.evaluate([msg("in", "Need 500 kW natural gas, 50Hz, quote please", 3), msg("in", "Stop messaging me", 1)], now=NOW)
        self.assertEqual(r["grade"], "D")
        self.assertTrue(r["stop"])


class FollowTests(unittest.TestCase):
    def plan(self, *messages, grade="A", stage="qualify", **kw):
        return crm.follow_plan(list(messages), grade, stage, now=NOW, **kw)

    def test_cadence_depends_on_grade(self):
        chat = [msg("in", "quote", 3, 1), msg("out", "sure", 2, 2)]
        self.assertEqual(self.plan(*chat, grade="A")["state"], "due")
        self.assertEqual(self.plan(*chat, grade="C")["state"], "scheduled")
        self.assertEqual(self.plan(*chat, grade="D")["state"], "off")

    def test_steps_advance_then_stop(self):
        chat = [msg("in", "quote", 20, 1), msg("out", "reply", 19, 2), msg("out", "f1", 17, 3), msg("out", "f2", 13, 4)]
        self.assertEqual(self.plan(*chat)["step"], 3)
        self.assertEqual(self.plan(*chat, msg("out", "f3", 5, 5))["state"], "off")

    def test_several_bubbles_count_once(self):
        chat = [msg("in", "quote", 3, 1)] + [msg("out", str(n), 2 - n / 100, n + 2) for n in range(4)]
        self.assertEqual(self.plan(*chat)["step"], 1)

    def test_reply_resets_everything(self):
        chat = [msg("in", "quote", 9, 1), msg("out", "a", 8, 2), msg("out", "b", 5, 3), msg("in", "still here", 0.1, 4)]
        self.assertEqual(self.plan(*chat)["state"], "reply")
        self.assertEqual(self.plan(*chat, stopped="1")["state"], "reply")

    def test_failed_message_is_not_a_reply(self):
        chat = [msg("in", "quote", 3, 1), {**msg("out", "x", 2, 2), "status": "failed"}]
        self.assertEqual(self.plan(*chat)["state"], "reply")

    def test_draft_never_mentions_price_or_dates(self):
        chat = [msg("in", "Price for 200 kW natural gas, 50Hz? Delivery time?", 3, 1), msg("out", "ok", 2, 2)]
        r = crm.evaluate(chat, now=NOW)
        for step in (1, 2, 3):
            for stage in ("qualify", "quoted"):
                text = crm.follow_draft(chat, r, stage, step, "Omar Ali")
                self.assertNotRegex(text, r"\$|USD|\bdays\b|\bweeks\b|discount")
                self.assertTrue(text.startswith("Hi Omar"))


class ServiceTests(_Base):
    def person(self, text, minutes=5, name="A"):
        cid = self.add_customer(name + str(os.urandom(3).hex()))
        self.say(cid, "inbound", text, minutes)
        return cid

    def say(self, cid, way, text, minutes=0, kind=None):
        with db.db_write() as w:
            w.execute("INSERT INTO conversations(customer_id,direction,content,status,send_kind,sent_at) VALUES(?,?,?,?,?,?)",
                      (cid, way, text, "received" if way == "inbound" else "sent", "inbound" if way == "inbound" else kind or "manual",
                       (datetime.now() - timedelta(minutes=minutes)).isoformat()))

    def test_queue_puts_best_customer_first(self):
        spam = self.person("we offer best sea freight rates", 500)
        good = self.person("Need 2 units 500 kW natural gas prime 50Hz 400V for our factory, quote please", 1)
        self.assertEqual(crm_service.desk()["todo"], [good, spam])

    def test_parallel_reads_and_writes_do_not_mix(self):
        """页面会同时发起好几个请求。共用连接时，这里必然报错。"""
        from concurrent.futures import ThreadPoolExecutor
        ids = [self.person(f"Need {n} kW natural gas, 50Hz", n) for n in range(100, 112)]

        def job(n):
            if n % 10 == 0:
                db.save_message(ids[n % 12], "inbound", "ping")
            elif n % 3 == 0:
                self.assertEqual(crm_service.overview()["counts"]["customers"], 12)
            elif n % 3 == 1:
                self.assertEqual(crm_service.detail(ids[n % 12])["id"], ids[n % 12])
            else:
                ops.alerts()
                ops.costs()
        with ThreadPoolExecutor(12) as pool:
            list(pool.map(job, range(240)))

    def test_stage_moves_forward_only_and_respects_people(self):
        cid = self.person("Need 500 kW natural gas")
        self.assertEqual(crm_service.detail(cid)["stage"], "qualify")
        self.say(cid, "outbound", "Our quotation is attached.")
        self.assertEqual(crm_service.detail(cid)["stage"], "quoted")
        crm_service.set_stage(cid, "lost", "me", "价格高")
        self.say(cid, "outbound", "Our quotation is attached again.")
        d = crm_service.detail(cid)
        self.assertEqual(d["stage"], "lost")
        self.assertEqual([x["to_stage"] for x in d["log"]], ["lost", "quoted", "qualify"])

    def test_returning_customer_is_not_pushed_back_to_won(self):
        cid = self.person("Need 500 kW natural gas", 60 * 24 * 90)
        db.create_order_record(cid, {"product": "x", "status": "delivered"})
        with db.db_write() as w:
            w.execute("UPDATE orders SET created_at=?", ((datetime.now() - timedelta(days=60)).isoformat(),))
        self.assertEqual(crm_service.detail(cid)["stage"], "won")
        crm_service.set_stage(cid, "qualify", "me")
        self.say(cid, "inbound", "We need one more unit, 300 kW")
        self.assertEqual(crm_service.detail(cid)["stage"], "qualify")
        db.create_order_record(cid, {"product": "y", "status": "confirmed"})
        with db.db_write() as w:
            w.execute("UPDATE orders SET created_at=? WHERE product='y'", ((datetime.now() + timedelta(seconds=5)).isoformat(),))
        self.assertEqual(crm_service.detail(cid)["stage"], "won")

    def test_overview_counts(self):
        good = self.person("Need 2 units 500 kW natural gas prime 50Hz 400V for our factory, quote please", 1)
        quiet = self.person("Need 200 kW natural gas, quote", 60 * 24 * 5)
        self.say(quiet, "outbound", "ok", 60 * 24 * 4)
        with db.db_write() as w:
            w.execute("UPDATE customers SET phone='971500000777' WHERE id=?", (good,))
        db.create_order_record(good, {"product": "x", "status": "cancelled"})
        o = crm_service.overview()
        self.assertEqual(([r["id"] for r in o["reply"]], [r["id"] for r in o["follow"]]), ([good], [quiet]))
        self.assertEqual((o["counts"]["todo"], o["counts"]["key"], o["counts"]["today"], o["counts"]["orders"]), (2, 1, 1, 0))
        self.assertEqual((sum(d["in"] for d in o["series"]), sum(d["out"] for d in o["series"]), len(o["series"])), (2, 1, 7))
        self.assertEqual([c["id"] for c in o["clock"]], [good])

    def test_lost_needs_a_reason(self):
        cid = self.person("hi")
        with self.assertRaises(ValueError):
            crm_service.set_stage(cid, "lost", "me", " ")

    def test_manual_grade_wins_and_feeds_agreement(self):
        cid = self.person("hello")
        crm_service.set_grade(cid, "A")
        d = crm_service.detail(cid)
        self.assertEqual((d["grade"], d["auto_grade"]), ("A", "C"))
        self.assertEqual(crm_service.agreement(), {"checked": 1, "agree": 0})

    def test_stop_ends_this_round_only(self):
        cid = self.person("Need 500 kW natural gas, quote", 60 * 24 * 4)
        self.say(cid, "outbound", "ok", 60 * 24 * 3)
        self.assertEqual(crm_service.detail(cid)["plan"]["state"], "due")
        crm_service.set_follow(cid, "stop")
        self.assertEqual(crm_service.detail(cid)["plan"]["state"], "off")
        self.say(cid, "inbound", "hello again", 60 * 24 * 2)
        self.say(cid, "outbound", "hi", 60 * 24 * 2 - 5)
        self.assertEqual(crm_service.detail(cid)["plan"]["state"], "scheduled")

    def test_batch_scoring_no_longer_breaks_foreign_key(self):
        cid = self.person("Need 500 kW natural gas, 50Hz, quote please")
        import agent_brain
        import scoring_engine
        self.assertEqual(scoring_engine.score_all_customers()["total"], 1)
        agent_brain.daily_agent_workflow()
        self.assertIn(db.get_lead_score(cid)["segment"], ("hot", "warm"))

    def test_deleting_customer_removes_crm_rows(self):
        cid = self.person("Need 500 kW natural gas")
        crm_service.detail(cid)
        db.delete_customer_cascade(cid)
        for table in ("crm_profile", "crm_stage_log"):
            self.assertEqual(db.get_connection().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    # 成本与告警
    def client(self, error=None):
        calls = []

        def create(**kw):
            calls.append(kw)
            if error:
                raise error
            return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=500_000,
                                                         prompt_tokens_details=SimpleNamespace(cached_tokens=200_000)))
        inner = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        inner.with_options = lambda **kw: inner
        return llm_meter.metered(inner), calls

    def test_cost_and_hard_stop(self):
        llm_meter.save_settings({"daily_budget": 0.5})
        client, calls = self.client()
        client.with_options(timeout=1).chat.completions.create(model="m", messages=[])
        self.assertAlmostEqual(llm_meter.spent_today(), .8 * .30 + .2 * .006 + .5 * 1.2)
        with self.assertRaises(llm_meter.BudgetExceeded):
            client.chat.completions.create(model="m", messages=[])
        self.assertEqual(len(calls), 1)
        self.assertIn("budget", [a["key"] for a in ops.alerts()])
        llm_meter.save_settings({"hard_stop": False})
        client.chat.completions.create(model="m", messages=[])
        self.assertEqual(len(calls), 2)

    def test_failures_are_recorded_without_content(self):
        client, _ = self.client(RuntimeError("secret customer text"))
        for _ in range(5):
            with self.assertRaises(RuntimeError):
                client.chat.completions.create(model="m", messages=[{"role": "user", "content": "secret"}])
        dump = json.dumps([dict(r) for r in db.get_connection().execute("SELECT * FROM llm_calls")])
        self.assertNotIn("secret", dump)
        self.assertIn("ai", [a["key"] for a in ops.alerts()])

    def test_bad_budget_is_rejected(self):
        for value in ("abc", -1, float("nan"), 1e9):
            with self.assertRaises(ValueError):
                llm_meter.save_settings({"daily_budget": value})

    def test_backup_opens_and_old_ones_are_pruned(self):
        import backup
        self.person("hello")
        folder = Path(self.tmp.name)
        files = [backup.run(folder, self.db_path, keep=2) for _ in range(3)]
        self.assertEqual(backup.verify(files[-1]), {"ok": True, "customers": 1, "messages": 1})
        self.assertEqual(len(backup.listing(folder)), 2)


class PermissionTests(unittest.TestCase):
    def test_matrix(self):
        import team
        P = "/admin/api"
        cases = [  # 方法, 路径, 管理员, 销售, 只读
            ("GET", "/crm/desk", 1, 1, 1), ("GET", "/qr", 1, 0, 0), ("GET", "/proxy", 1, 0, 0), ("GET", "/ops/summary", 1, 0, 0),
            ("GET", "/ops/backup/x.zip", 1, 0, 0), ("GET", "/audit", 1, 0, 0), ("GET", "/activity", 1, 0, 0),
            ("POST", "/send-manual", 1, 1, 0), ("POST", "/crm/customers/3/file", 1, 1, 0), ("GET", "/crm/media/3", 1, 1, 1), ("GET", "/ops/access", 1, 0, 0), ("POST", "/account/password", 1, 1, 1), ("POST", "/crm/customers/3/stage", 1, 1, 0), ("PUT", "/orders/3", 1, 1, 0),
            ("DELETE", "/orders/3", 1, 0, 0), ("DELETE", "/customers/3", 1, 0, 0), ("POST", "/setup", 1, 0, 0),
            ("POST", "/ops/model", 1, 0, 0), ("POST", "/bot-state/toggle", 1, 0, 0), ("POST", "/some/new/endpoint", 1, 0, 0),
            ("POST", "/followups/batch/start", 1, 0, 0), ("POST", "/team/invite", 0, 0, 0), ("POST", "/team/members/abc", 0, 0, 0)]
        for method, path, *want in cases:
            got = [int(team.allowed(r, method, P + path)) for r in ("admin", "sales", "viewer")]
            self.assertEqual(got, want, (method, path))
            self.assertTrue(team.allowed("owner", method, P + path))


TEAM_PROBE = r"""
import json
from fastapi.testclient import TestClient
import api_server, accounts, scheduler, team
app = api_server.app
def client(): return TestClient(app, client=("127.0.0.1", 50000))
boss, sales, other = client(), client(), client()
A = "/admin/api"
assert boss.post("/api/auth/bootstrap", json={"email":"boss@example.com","password":"password123"}).status_code == 200
assert other.post("/api/auth/register", json={"email":"other@example.com","password":"password123"}).status_code == 200
cid = boss.post(A+"/crm/customers", json={"name":"Omar","phone":"971500000101"}).json()["id"]
out = {}
path = boss.post(A+"/team/invite", json={"role":"sales"}).json()["path"]
token = path.split("#")[1]
out["bad_password"] = sales.post("/api/auth/join", json={"token":token,"email":"s@example.com","password":"123"}).status_code
out["join"] = sales.post("/api/auth/join", json={"token":token,"email":"s@example.com","password":"password123"}).status_code
out["reuse"] = client().post("/api/auth/join", json={"token":token,"email":"x@example.com","password":"password123"}).status_code
out["me"] = sales.get(A+"/crm/me").json()["role"]
out["sees"] = [r["name"] for r in sales.get(A+"/crm/board").json()["rows"]]
out["other_sees"] = other.get(A+"/crm/board").json()["rows"]
out["stage"] = sales.post(f"{A}/crm/customers/{cid}/stage", json={"stage":"selected"}).status_code
out["delete"] = sales.delete(f"{A}/customers/{cid}").status_code
out["setup"] = sales.post(A+"/setup", json={"api_key":"x"}).status_code
out["cross_site"] = boss.post(A+"/bot-state/toggle", json={}, headers={"Origin":"https://evil.example.com"}).status_code
out["log_actor"] = boss.get(f"{A}/crm/customers/{cid}").json()["log"][0]["actor"]
out["audit"] = [(r["actor"], r["action"]) for r in boss.get(A+"/audit").json()["items"]][:1]
out["tenants"] = sorted(t.email for t in scheduler._iter_tenants())
uid = [m["id"] for m in boss.get(A+"/team/members").json()["items"] if m["email"]=="s@example.com"][0]
out["foreign_kick"] = other.post(f"{A}/team/members/{uid}", json={"remove":True}).status_code
out["kick"] = boss.post(f"{A}/team/members/{uid}", json={"remove":True}).status_code
out["after_kick"] = sales.get(A+"/crm/me").status_code
out["login_after_kick"] = client().post("/api/auth/login", json={"email":"s@example.com","password":"password123"}).status_code
t2 = boss.post(A+"/team/invite", json={"role":"viewer"}).json()["path"].split("#")[1]
back = client()
out["steal"] = back.post("/api/auth/join", json={"token":t2,"email":"other@example.com","password":"password999"}).status_code
out["rejoin"] = back.post("/api/auth/join", json={"token":t2,"email":"s@example.com","password":"newpassword1"}).status_code
out["rejoin_role"] = back.get(A+"/crm/me").json()["role"]
out["home"] = "app-core.js" in boss.get("/").text
out["classic"] = "page-dashboard" in boss.get("/classic").text
print("RESULT"+json.dumps(out))
"""


class TeamFlowTest(unittest.TestCase):
    def test_full_flow(self):
        with tempfile.TemporaryDirectory() as data:
            env = {**os.environ, "WHATSAPP_BOT_DATA_DIR": data, "PYTHONPATH": str(ROOT / "src"), "WA_ALLOW_SIGNUP": "1"}
            env.pop("WA_SIGNUP_CODE", None)
            p = subprocess.run([sys.executable, "-c", TEAM_PROBE], env=env, cwd=ROOT, capture_output=True, text=True, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        out = json.loads(p.stdout.split("RESULT")[1])
        self.assertEqual(out, {
            "bad_password": 400, "join": 200, "reuse": 400, "me": "sales", "sees": ["Omar"], "other_sees": [], "stage": 200,
            "delete": 403, "setup": 403, "cross_site": 403, "log_actor": "s@example.com", "audit": [["s@example.com", "修改阶段"]],
            "tenants": ["boss@example.com", "other@example.com"], "foreign_kick": 404, "kick": 200, "after_kick": 401,
            "login_after_kick": 401, "steal": 400, "rejoin": 200, "rejoin_role": "viewer", "home": True, "classic": True})


def _talk(*items):
    now = datetime.now()
    return [{"id": n, "direction": way, "content": text, "status": "sent" if way == "outbound" else "received",
             "message_type": "text", "sent_at": (now - timedelta(hours=ago)).isoformat(timespec="seconds")}
            for n, (ago, way, text) in enumerate(items, 1)]


class TodoRules(unittest.TestCase):
    def state(self, asked, text):
        return crm.follow_plan(_talk((3, "outbound", asked), (2, "inbound", text)), "A", "qualify")["state"]

    def test_courtesy_does_not_ask_for_a_reply(self):
        for text in ("ok thanks", "Thank you so much sir 🙏", "👍", "好的，谢谢"):
            self.assertEqual(self.state("Our brochure is attached.", text), "scheduled", text)
        for text in ("ok, what is the price?", "thanks, please send 2 units", "yes", "嗯" * 50 + "x"):
            self.assertEqual(self.state("Our brochure is attached.", text), "reply", text)

    def test_ok_after_our_question_still_needs_a_reply(self):
        self.assertEqual(self.state("Shall I prepare the contract?", "ok"), "reply")
        self.assertEqual(crm.follow_plan(_talk((2, "inbound", "thanks")), "A", "new")["state"], "reply")

    def test_old_waiting_chats_are_shelved_not_lost(self):
        old = crm.follow_plan(_talk((24 * 9, "inbound", "price for 500 kW?")), "A", "qualify")
        fresh = crm.follow_plan(_talk((1, "inbound", "hi")), "C", "new")
        self.assertTrue(old["state"] == "reply" and old["stale"])
        rows = [{"id": i, "grade": g, "plan": p, "last": {"at": p["since"]}} for i, g, p in ((1, "A", old), (2, "C", fresh))]
        self.assertEqual([r["id"] for r in crm_service.queue(rows)], [2])
        self.assertEqual([r["id"] for r in crm_service.shelved(rows)], [1])

    def test_recent_enquiries_come_before_cold_ones(self):
        rows = []
        for i, hours in enumerate((1, 30, 24 * 6, 24 * 3), 1):
            plan = crm.follow_plan(_talk((hours, "inbound", "price?")), "A", "qualify")
            rows.append({"id": i, "grade": "A", "plan": plan})
        self.assertEqual([r["id"] for r in crm_service.queue(rows)], [2, 1, 4, 3])

    def test_waiting_time_counts_from_first_unanswered_message(self):
        chat = _talk((30, "outbound", "Hello"), (6, "inbound", "price?"), (1, "inbound", "hello??"))
        self.assertEqual(crm.follow_plan(chat, "A", "new")["since"], chat[1]["sent_at"])

    def test_mark_no_reply_until_next_message(self):
        chat = _talk((2, "inbound", "just looking"))
        self.assertTrue(crm.follow_plan(chat, "B", "new", stopped="1")["marked"])
        chat.append({**chat[0], "id": 2, "content": "price?"})
        self.assertEqual(crm.follow_plan(chat, "B", "new", stopped="1")["state"], "reply")


class SiteLoad(unittest.TestCase):
    def power(self, text):
        return crm.extract_facts([{"id": 1, "direction": "inbound", "content": text}]).get("power", {}).get("value")

    def test_site_loads_are_not_the_requested_power(self):
        self.assertEqual(self.power("沼气150千瓦，常用负荷115kW，峰值170kW"), "150 kW")
        self.assertEqual(self.power("peak load 300 kW, we need a 250 kW unit"), "250 kW")
        self.assertEqual(self.power("最大功率 500kW 的燃气机多少钱"), "500 kW")
        self.assertEqual(self.power("average load is 120 kW"), "120 kW")


MODEL = os.getenv("GAS_TEST_MODEL")


@unittest.skipUnless(MODEL and all(find_spec(n) for n in ("langgraph", "mcp", "tokenizers")), "需要 GAS_TEST_MODEL 和 requirements-gas-v7.txt")
class PresalesDesk(_Base):
    """V9–V11 售前助手接进 V14 处理台后的行为。"""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, GAS_V8="1", GAS_V8_FLASH="0", GAS_V9="0", GAS_V10="0", GAS_V11="0",
                                     WHATSAPP_BOT_DATA_DIR=self.tmp.name, WHATSAPP_GAS_V5_MODEL=MODEL))
        self.cid = self.add_customer("SIM14")
        fixtures = Path(__file__).parent / "fixtures"
        self.spec = [("DemoSpec.pdf", (fixtures / "gas_v4" / "DemoSpec.pdf").read_bytes())]
        self.guides = [(p.name, p.read_bytes()) for p in sorted((fixtures / "gas_v11").glob("*.md"))]

    def ready(self):
        import presales_desk
        self.assertEqual(presales_desk.install("catalog", self.spec)["count"], 8)
        self.assertEqual(presales_desk.install("guides", self.guides)["count"], 12)
        presales_desk.switch(assistant=True)
        return presales_desk

    def ask(self, text):
        import asyncio
        import gas_tasks
        from message_router import handle_incoming_message
        asyncio.run(handle_incoming_message("SIM14", text, os.urandom(9).hex()))
        gas_tasks.tick()

    def test_from_upload_to_reviewed_draft(self):
        import presales_desk
        self.assertFalse(presales_desk.brief()["on"])  # 没有目录时不假装能用
        self.assertIsNone(presales_desk.suggestion(self.cid))
        self.ready()
        self.assertTrue(presales_desk.brief()["v11"])
        self.ask("请对比 BG-180 和 BG-320，有哪些差别？")
        import v14_api
        data = v14_api._customer(self.cid, 200)
        self.assertEqual(data["agent"]["state"], "review")
        self.assertEqual([p["code"] for p in data["agent"]["result"]["comparison"]], ["BG-180", "BG-320"])
        self.assertEqual(data["plan"]["state"], "reply")

    def test_correction_blocks_the_source_and_raises_an_alert(self):
        desk = self.ready()
        self.ask("请对比 BG-180 和 BG-320，有哪些差别？")
        import gas_v11
        a = desk.suggestion(self.cid)
        self.assertNotIn("error", gas_v11.submit(self.cid, a["mid"], a["trace"], a["result"]["sources"][0]["id"], "功率需要复核"))
        self.assertEqual(desk.suggestion(self.cid)["state"], "handoff")
        self.assertIn("corrections", [x["key"] for x in ops.alerts()])

    def test_bad_upload_keeps_the_old_catalog(self):
        desk = self.ready()
        for files in ([("x.pdf", b"nope")], [("x.exe", b"x")], []):
            with self.assertRaises(ValueError):
                desk.install("catalog", files)
        with self.assertRaises(ValueError):
            desk.install("guides", [("a.md", b"no heading")])
        self.assertEqual((len(desk.status()["models"]), len(desk.status()["guides"])), (8, 12))

    def test_mcp_is_visible_and_really_runs(self):
        import asyncio
        import presales_desk
        with self.assertRaises(ValueError):
            asyncio.run(presales_desk.mcp_test())  # 没有目录时说清楚，不报内部错误
        self.ready()
        self.assertEqual(presales_desk.status()["mcp"]["calls"], 0)
        self.ask("沼气 150 kW 连续运行，60 Hz")
        m = presales_desk.status()["mcp"]
        self.assertEqual((m["calls"], m["last"]["ok"]), (2, True))
        r = asyncio.run(presales_desk.mcp_test())
        self.assertEqual((r["models"], len(r["tools"])), (8, 3))

    def test_switch_keeps_other_settings(self):
        import presales_desk
        env = Path(self.tmp.name) / ".env"
        env.write_text("LLM_API_KEY=keep-me\n# note\nGAS_V9=0\n", encoding="utf-8")
        presales_desk.switch(assistant=True, flash=False)
        text = env.read_text(encoding="utf-8")
        self.assertIn("LLM_API_KEY=keep-me", text)
        self.assertEqual(text.count("GAS_V9="), 1)
        self.assertIn("GAS_V9=1", text)

    def test_cloud_wording_counts_towards_the_budget(self):
        import gas_flash
        import httpx
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": "ok"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}
        response = httpx.Response(200, json=reply, request=httpx.Request("POST", "https://api.deepseek.com"))
        with patch.dict(os.environ, DEEPSEEK_API_KEY="test"), patch("httpx.Client.post", return_value=response) as post:
            gas_flash.request({"q": 1})
            self.assertGreater(llm_meter.spent_today(), 0)
            llm_meter.save_settings({"daily_budget": 0.0001, "hard_stop": True})
            with self.assertRaises(llm_meter.BudgetExceeded):
                gas_flash.request({"q": 1})
            self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()


class PageCache(unittest.TestCase):
    def test_changed_scripts_get_a_new_address(self):
        import re as _re
        import pages
        html = pages.page("app.html").body.decode()
        links = _re.findall(r"/assets/([\w.-]+\.(?:js|css))(\?v=\w+)?", html)
        self.assertGreater(len(links), 5)
        self.assertTrue(all(v for _, v in links), links)  # 漏掉一个，更新后浏览器就可能继续用旧的


class ClaudeConfig(unittest.TestCase):
    """接入 Claude 桌面版时，不能弄坏用户已有的配置。"""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "Claude" / "claude_desktop_config.json"

    def test_adds_and_removes_only_its_own_entry(self):
        from connect_claude import update
        entry, before = {"command": "python", "args": ["x"]}, {"theme": "dark", "mcpServers": {"files": {"command": "npx"}}}
        self.assertTrue(update(self.path, entry))  # 文件和文件夹都还没有
        self.path.write_text(json.dumps(before), encoding="utf-8")
        self.assertTrue(update(self.path, entry))
        now = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((now["theme"], set(now["mcpServers"])), ("dark", {"files", "gas-catalog"}))
        self.assertFalse(update(self.path, entry))
        self.assertTrue(update(self.path, None))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), before)
        self.assertGreaterEqual(len(list(self.path.parent.glob("*.backup-*.json"))), 1)

    def test_leaves_a_broken_file_alone(self):
        from connect_claude import update
        self.path.parent.mkdir()
        for text in ("{bad", "[]", '{"mcpServers": []}'):
            self.path.write_text(text, encoding="utf-8")
            with self.assertRaises(SystemExit):
                update(self.path, {"command": "x"})
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)


@unittest.skipUnless(os.name == "posix", "只在 macOS 和 Linux 上用")
class StartCommandTests(unittest.TestCase):
    def test_real_use_never_auto_replies_and_keeps_data_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, home = Path(tmp) / "app", Path(tmp) / "home"
            for d in (".venv-demo/bin", "bridge/node_modules", "bin"):
                (root / d).mkdir(parents=True)
            home.mkdir()
            (root / "start.command").write_bytes((ROOT / "start.command").read_bytes())
            for f in (".venv-demo/ready", "bridge/node_modules/.ready"):
                (root / f).touch()
            fake = '#!/bin/bash\ncase "$1" in *demo_v14.py) exit 0;; esac\necho "ARGS $*"; env\n'
            for name, text in ((".venv-demo/bin/python", fake), ("bin/node", "#!/bin/bash\nexit 0\n"), ("bin/caffeinate", '#!/bin/bash\nshift; exec "$@"\n')):
                (root / name).write_text(text, encoding="utf-8")
                (root / name).chmod(0o755)
            env = {"PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(home), "WA_DEMO": "1", "GAS_V8": "0"}
            out = subprocess.run(["bash", str(root / "start.command"), "--no-browser"], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stdout.splitlines()
        self.assertIn("GAS_V8=1", lines)
        self.assertIn("WA_ALLOW_SIGNUP=0", lines)
        self.assertFalse([x for x in lines if x.startswith(("WA_DEMO=", "WHATSAPP_GAS_V5_MODEL="))])
        self.assertIn(f"ARGS src/web_main.py --port 8000 --data-dir {home / 'WhatsApp-Data'} --no-browser", lines)


@unittest.skipUnless(find_spec("sklearn"), "需要 requirements-gas-v7.txt")
class ForeignParameterTests(unittest.TestCase):
    def test_named_parameter_is_found_without_help_from_vectors(self):
        import numpy as np
        import gas_rag
        with tempfile.TemporaryDirectory() as tmp, patch.object(gas_rag, "encode", lambda texts, _: np.ones((len(texts), 4), "float32") / 2):
            index = Path(tmp) / "x.sqlite"
            gas_rag.build([ROOT / "tests/fixtures/gas_v4/DemoSpec.pdf"], index, None)
            for question, field in (("ما هو جهد BG-090؟", "Voltage"), ("كم وزن BG-090؟", "Dry weight"), ("¿Qué voltaje tiene BG-090?", "Voltage"), ("Peso do BG-090?", "Dry weight")):
                got = gas_rag.answer(question, index, None)
                self.assertEqual((got["action"], [s["field"] for s in got["sources"]]), ("answer", [field]), question)


MEDIA_PROBE = r"""
import asyncio, json, os, time
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
import api_server, accounts, backup, tenancy
from pathlib import Path
app = api_server.app
def client(ip="127.0.0.1"): return TestClient(app, client=(ip, 50000))
boss, ipad, other, A = client(), client("192.168.1.9"), client(), "/admin/api"
root = Path(os.environ["WHATSAPP_BOT_DATA_DIR"]); folder = root / "data" / "media"
P = {"email":"boss@example.com","password":"password123"}
boss.post("/api/auth/bootstrap", json=P); other.post("/api/auth/register", json={"email":"o@example.com","password":"password123"})
out = {}
# 收到的文件
from message_router import handle_incoming_message
folder.mkdir(parents=True)
png, page = "a"*32 + ".png", "b"*32 + ".bin"
(folder/png).write_bytes(b"\x89PNG demo"); (folder/page).write_bytes(b"<script>alert(1)</script>")
(root/"secret.txt").write_text("x")
async def feed():
    send = lambda mid, media, kind: handle_incoming_message("971500000101", "[x]", mid, message_type=kind, name="Omar", media=media)
    me = accounts.get_user_by_email("boss@example.com")
    t = tenancy.set_current(tenancy.Tenant(me["id"], me["email"], Path(me["data_dir"])))
    try: return [(await send(*a))["conversation_id"] for a in (
        ("M1", {"file":png,"mime":"image/png","name":"","size":9}, "image"),
        ("M2", {"file":page,"mime":"text/html; charset=utf-8","name":"../../a\u202egpj.html","size":9}, "document"),
        ("M3", {"file":"../../secret.txt","mime":"image/png","name":"","size":1}, "image"),
        ("M4", {"mime":"video/mp4","name":"","size":99,"error":"too_large"}, "video"))]
    finally: tenancy.reset_current(t)
m1, m2, m3, m4 = asyncio.run(feed())
cid = boss.get(A+"/crm/desk").json()["rows"][0]["id"]
r = boss.get(f"{A}/crm/media/{m1}"); out["image"] = [r.status_code, r.headers["content-type"], r.headers["content-disposition"].split(";")[0]]
r = boss.get(f"{A}/crm/media/{m2}"); out["html"] = [r.status_code, r.headers["content-type"], r.headers["content-disposition"].split(";")[0], "/" in r.headers["content-disposition"].split("=",1)[1]]
out["traversal"] = boss.get(f"{A}/crm/media/{m3}").status_code
out["other"] = [other.get(f"{A}/crm/media/{m1}").status_code, client().get(f"{A}/crm/media/{m1}").status_code]
out["seen"] = [bool(m.get("media") and m["media"]["ok"]) for m in boss.get(f"{A}/crm/customers/{cid}").json()["messages"]]
out["leak"] = png in boss.get(f"{A}/crm/customers/{cid}").text
# 发送文件
def send(name, data, result):
    with patch("bridge_client.send_file", AsyncMock(return_value=result)) as f:
        r = boss.post(f"{A}/crm/customers/{cid}/file", files={"file":(name, data)}, data={"caption":"see page 2"})
        return r.status_code, r.json(), f
ok = {"status":"sent","message_id":"W1","error":None}
code, body, f = send("Quotation 500kW.pdf", b"%PDF-1.7", ok)
out["send"] = [code, body["status"], f.call_args.args[0], f.call_args.args[2:]]
last = boss.get(f"{A}/crm/customers/{cid}").json()["messages"][-1]; out["row"] = [last["content"], last["status"], last["media"]["name"]]
out["unknown"] = send("a.pdf", b"%PDF", {"status":"unknown","message_id":None,"error":"timeout"})[1]["error"][:6]
out["refused"] = [send(n, d, ok)[0] for n, d in (("virus.exe", b"MZ"), ("page.html", b"<p>"), ("fake.pdf", b"MZ"), ("empty.pdf", b""))]
# 删除客户后，文件也删掉
for f in folder.iterdir(): os.utime(f, (time.time()-3600,)*2)
boss.delete(f"{A}/customers/{cid}"); out["left"] = len(list(folder.iterdir()))
# 密码和设备
out["ipad"] = ipad.post("/api/auth/login", json=P).status_code
out["devices"] = [x["here"] for x in boss.get(A+"/account/sessions").json()["items"]].count(False)
out["wrong"] = boss.post(A+"/account/password", json={"current":"nope","new":"newpassword1"}).status_code
out["short"] = boss.post(A+"/account/password", json={"current":"password123","new":"123"}).status_code
out["changed"] = boss.post(A+"/account/password", json={"current":"password123","new":"newpassword1"}).status_code
out["still_in"] = [boss.get(A+"/crm/me").status_code, ipad.get(A+"/crm/me").status_code]
out["old_password"] = client().post("/api/auth/login", json=P).status_code
ipad.post("/api/auth/login", json={**P, "password":"newpassword1"}); out["signout"] = boss.post(A+"/account/sign-out-others", json={}).json()["count"]
out["after"] = [boss.get(A+"/crm/me").status_code, ipad.get(A+"/crm/me").status_code]
out["csp"] = ["script-src 'self';" in boss.get(p).headers.get("content-security-policy","") for p in ("/", "/join")] + ["script-src 'self';" in client().get("/login").headers.get("content-security-policy","")]
out["accounts_backup"] = backup.accounts_copy(root).stat().st_size > 0
print("RESULT"+json.dumps(out, ensure_ascii=False))
"""


class MediaAndAccountTest(unittest.TestCase):
    def test_full_flow(self):
        with tempfile.TemporaryDirectory() as data:
            env = {**os.environ, "WHATSAPP_BOT_DATA_DIR": data, "PYTHONPATH": str(ROOT / "src"), "WA_ALLOW_SIGNUP": "1", "GAS_V8": "1"}
            env.pop("WA_SIGNUP_CODE", None)
            p = subprocess.run([sys.executable, "-c", MEDIA_PROBE], env=env, cwd=ROOT, capture_output=True, text=True, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        self.assertEqual(json.loads(p.stdout.split("RESULT")[1]), {
            "image": [200, "image/png", "inline"], "html": [200, "application/octet-stream", "attachment", False],
            "traversal": 404, "other": [404, 401], "seen": [True, True, False, False], "leak": False,
            "send": [200, "sent", "971500000101", ["application/pdf", "Quotation 500kW.pdf", "see page 2"]],
            "row": ["[文件] Quotation 500kW.pdf see page 2", "sent", "Quotation 500kW.pdf"], "unknown": "不确定有没有",
            "refused": [400, 400, 400, 400], "left": 0,
            "ipad": 200, "devices": 1, "wrong": 400, "short": 400, "changed": 200, "still_in": [200, 401], "old_password": 401,
            "signout": 1, "after": [200, 401], "csp": [True, True, True], "accounts_backup": True})
