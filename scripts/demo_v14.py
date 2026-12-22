#!/usr/bin/env python3
"""V14 演示：一条命令打开，不需要 WhatsApp 或 API Key。

    python scripts/demo_v14.py

找到 V8–V11 用过的本地向量模型时，会同时打开售前助手（选型、对比、查手册）。没有也能运行，只是少这一块。

数据放在临时目录，关掉程序就清空。消息发给本机的模拟连接，不会真的发出去。
"""
import argparse
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMAIL, PASSWORD = "demo@example.com", "demo-password"


class FakeBridge(BaseHTTPRequestHandler):
    count = 0

    def _json(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._json({"authenticated": True, "phone": "+00 000 0000"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        FakeBridge.count += 1
        self._json({"status": "sent", "message_id": f"DEMO-{time.time_ns()}"})

    def log_message(self, *args):
        pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


FILES = {"tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
         "model_quantized.onnx": "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc"}


def find_model():
    """找本机已有的向量模型。只认校验值完全一致的文件，不会下载任何东西。"""
    places = [os.getenv("GAS_TEST_MODEL"), os.getenv("WHATSAPP_GAS_V5_MODEL"), "~/.cache/whatsapp-gas/minilm", str(ROOT / "model"), str(ROOT.parent / "model")]
    if sys.platform == "darwin":  # 用 macOS 自带的索引，很快
        try:
            found = subprocess.run(["mdfind", "-name", "model_quantized.onnx"], capture_output=True, text=True, timeout=10).stdout.splitlines()
            places += [str(Path(p).parent) for p in found[:20]]
        except (OSError, subprocess.SubprocessError):
            pass
    for place in filter(None, places):
        folder = Path(place).expanduser()
        try:
            if all(hashlib.sha256((folder / name).read_bytes()).hexdigest() == want for name, want in FILES.items()):
                return folder
        except OSError:
            continue
    return None


def agent_ready() -> bool:
    return all(find_spec(n) for n in ("onnxruntime", "tokenizers", "langgraph", "mcp"))


IN, OUT = "inbound", "outbound"
H = 60  # 分钟
PEOPLE = [
    ("Omar Al-Farsi", "971500000101", "Gulf Power Solutions", [
        (30 * H, IN, 0, "Hi, we are building a cold storage site in Dubai. Do you have a 500 kW natural gas generator?"),
        (30 * H - 2, OUT, 1, "Hello Omar! Yes. To size it correctly, could you share the voltage and whether it runs continuously?"),
        (12, IN, 0, "400V 50Hz, prime power, 2 units. Please send your quotation and delivery time, we decide this month.")]),
    ("Nguyen Van An", "84900000202", "Mekong Agro Energy", [
        (7 * H, IN, 0, "Can your generators run on biogas from our pig farm?"),
        (7 * H - 1, OUT, 1, "Yes, we offer a biogas version. It needs at least 50% methane. Do you know the methane content?"),
        (5 * H, IN, 0, "Around 60%. What is the delivery time?")]),
    ("Ahmed Hassan", "966500000404", "Desert Grid Contracting", [
        (3 * 24 * H, IN, 0, "Please send the price for 2 units of 1000 kW natural gas, 60Hz 480V."),
        (3 * 24 * H - 3, OUT, 1, "Hi Ahmed, noted: 2 × 1000 kW, 480V/60Hz. Will these run in parallel with the grid or in island mode?"),
        (2 * 24 * H, IN, 0, "Island mode, for an oilfield camp."),
        (2 * 24 * H - 40, OUT, 0, "Understood. Our quotation is attached, including the paralleling panel.")]),
    ("王经理", "8613800000808", "华东纺织", [
        (26 * H, IN, 0, "你好，我们工厂想上一台天然气发电机，大概 800 千瓦，10kV。"),
        (25 * H, OUT, 0, "王经理您好，800kW 可以做。请问是常用还是备用？")]),
    ("Siti Rahma", "62810000303", "Nusantara Industrial Park", [
        (9 * 24 * H, IN, 0, "We need 1 MW gas genset for our industrial park, parallel with grid."),
        (9 * 24 * H - 30, OUT, 1, "Thank you Siti. Could you confirm the voltage and frequency?"),
        (6 * 24 * H, OUT, 0, "Hi Siti, just checking if you have the voltage information.")]),
    ("Ploy Srisuk", "66800000505", "Siam Cold Chain", [
        (50, IN, 0, "Hello, what is the price of a 300 kW LPG generator?"),
        (48, OUT, 1, "Hi Ploy! Happy to help. Is it for standby or continuous use, and which voltage do you need?")]),
    ("Carlos Mendes", "56900000606", "Andes Mining Services", [
        (8 * 24 * H, IN, 0, "We may need gensets next year for a mine at 3,200 m altitude."),
        (8 * 24 * H - 5, OUT, 1, "Thanks Carlos. At that altitude we would plan for derating. Happy to size it once your load is known.")]),
    ("Priya Nair", "94770000707", "", [(8, IN, 0, "Hello, do you sell generators?")]),
    ("Leo", "8613900000909", "", [(3 * H, IN, 0, "你好，我是做网站推广服务的，方便聊聊吗")]),
    ("Grace Wanjiku", "254700000111", "Coast Hospital", [
        (40 * 24 * H, IN, 0, "RFQ: 1 unit 250 kVA natural gas standby generator for hospital, 400V 50Hz."),
        (39 * 24 * H, OUT, 0, "Dear Grace, our quotation is attached."),
        (30 * 24 * H, IN, 0, "Approved. We will place the order and send the deposit."),
        (29 * 24 * H, OUT, 0, "Thank you Grace, deposit received. Production has started.")]),
]

# 打开售前助手时多放两位，正好对应演示目录里的机型
AGENT_PEOPLE = [
    ("Fatima Noor", "971500000212", "Oasis Farms", [
        (3 * H, IN, 0, "Hi, we have biogas from a dairy farm and need continuous power."),
        (3 * H - 4, OUT, 0, "Hello Fatima, thank you. We have two biogas models, BG-180 and BG-320."),
        (25, IN, 0, "Please compare BG-180 and BG-320. What are the differences?")]),
    ("陈志远", "66800000515", "泰国呵叻农场", [
        (40, IN, 0, "沼气150千瓦，连续运行，60Hz，海拔800米，常用负荷115kW，峰值170kW，现场电压440V")]),
]


def seed(path: Path, extra=()) -> None:
    import sqlite3
    now = datetime.now()
    db = sqlite3.connect(path)
    for cid, (name, phone, company, talk) in enumerate([*PEOPLE, *extra], 1):
        db.execute("INSERT INTO customers(id,phone,name,company,notes) VALUES(?,?,?,?,?)", (cid, phone, name, company, "演示客户"))
        for ago, way, ai, text in talk:
            db.execute("INSERT INTO conversations(customer_id,direction,content,status,send_kind,ai_generated,sent_at) VALUES(?,?,?,?,?,?,?)",
                       (cid, way, text, "received" if way == IN else "sent", "inbound" if way == IN else "instant_reply" if ai else "manual", ai,
                        (now - timedelta(minutes=ago)).isoformat(timespec="seconds")))
    # 老客户最近一周的日常沟通，让走势图有内容
    chat = [("Could you share a production photo?", "Sure, I will send it this afternoon."), ("Thanks. Is the control panel ready?", "Yes, it passed the test."),
            ("Please confirm the packing list.", "Confirmed, the list is in your email.")]
    for d, n in enumerate((3, 2, 1, 2, 4, 5, 4)):
        for k in range(n):
            for way, off in ((IN, 0), (OUT, 20)):
                at = (now - timedelta(days=d)).replace(hour=0, minute=5, second=0) + timedelta(minutes=k * 45 + off) if d else now - timedelta(minutes=30 + (n - k) * 40 - off)
                db.execute("INSERT INTO conversations(customer_id,direction,content,status,send_kind,ai_generated,sent_at) VALUES(10,?,?,?,?,0,?)",
                           (way, chat[k % 3][way == OUT], "received" if way == IN else "sent", "inbound" if way == IN else "manual", at.isoformat(timespec="seconds")))
    db.execute("INSERT INTO orders(order_no,customer_id,product,quantity,unit_price,total_amount,status,order_date,delivery_date) VALUES(?,?,?,?,?,?,?,?,?)",
               ("DEMO-001", 10, "200 kW 天然气备用机组", 1, 52000, 52000, "processing", (now - timedelta(days=28)).date().isoformat(), (now + timedelta(days=30)).date().isoformat()))
    db.execute("INSERT INTO product_docs(title,content) VALUES(?,?)", ("燃气机组选型表（演示）", "100 到 1000 kW 机组的电压、耗气量和降容规则。演示资料，不能用于真实选型。"))
    db.commit()
    db.close()


def prepare_agent(client, path: Path) -> None:
    """用仓库自带的虚构目录和手册，给还没回复的客户备好草稿。"""
    import sqlite3
    fixtures = ROOT / "tests" / "fixtures"
    for kind, paths in (("catalog", [fixtures / "gas_v4" / "DemoSpec.pdf"]), ("guides", sorted((fixtures / "gas_v11").glob("*.md")))):
        files = [("files", (p.name, p.read_bytes(), "application/octet-stream")) for p in paths]
        if files:
            client.post(f"/admin/api/assistant/{kind}", files=files, timeout=120).raise_for_status()
    client.post("/admin/api/assistant/switch", json={"assistant": True}).raise_for_status()
    db = sqlite3.connect(path)
    waiting = db.execute("SELECT customer_id,id FROM conversations m WHERE direction='inbound' AND id=(SELECT MAX(id) FROM conversations WHERE customer_id=m.customer_id)").fetchall()
    db.close()
    for cid, mid in waiting:
        client.post(f"/admin/api/agent/draft/{cid}/{mid}", json={}, timeout=60)


def seed_costs(path: Path) -> None:
    import sqlite3
    now, db = datetime.now(), sqlite3.connect(path)
    for d in range(14):
        for n in range(6 + (d * 7) % 11):
            at = now - timedelta(days=d, minutes=n * 9)
            feature = ("自动回复", "提取客户信息", "回复草稿")[n % 3]
            tin, tout = 1800 + n * 130, 90 + n * 12
            db.execute("INSERT INTO llm_calls(at,feature,model,in_tokens,cached_tokens,out_tokens,ms,outcome,cost) VALUES(?,?,?,?,?,?,?,?,?)",
                       (at.isoformat(timespec="seconds"), feature, "demo", tin, 0, tout, 900 + n * 70, "ok", (tin * .3 + tout * 1.2) / 1e6))
    db.commit()
    db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=18814)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--model", type=Path, help="本地向量模型的文件夹。不填时自动查找")
    ap.add_argument("--no-agent", action="store_true", help="不打开售前助手")
    ap.add_argument("--find-model", action="store_true", help="只显示找到的模型位置")
    args = ap.parse_args()
    model = None if args.no_agent else args.model or find_model()
    if args.find_model:
        print(model or "")
        return 0
    if model and not agent_ready():
        print("找到了向量模型，但还没装售前助手的组件。运行 pip install -r requirements-gas-v7.txt 后可以体验。", file=sys.stderr)
        model = None
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"端口 {args.port} 已被占用，换一个试试：--port {args.port + 1}", file=sys.stderr)
            return 1
    # 直接关终端窗口时也要把子进程一起停掉
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    bridge = ThreadingHTTPServer(("127.0.0.1", free_port()), FakeBridge)
    threading.Thread(target=bridge.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="wa-demo-") as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_", "GAS_", "WHATSAPP_", "WA_"))}
        env.update(WA_DEMO="1", WHATSAPP_BOT_DATA_DIR=tmp, BRIDGE_PORT=str(bridge.server_port), BRIDGE_HOST="127.0.0.1", NO_PROXY="127.0.0.1,localhost")
        if model:
            env.update(GAS_V8="1", GAS_V7_PROMPT="off", GAS_V8_MODEL_PLAN="0", WHATSAPP_GAS_V5_MODEL=str(model.resolve()),
                       LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
        proc = subprocess.Popen([sys.executable, str(ROOT / "src" / "web_main.py"), "--port", str(args.port), "--data-dir", tmp,
                                 "--no-scheduler", "--no-browser"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import httpx
            base = f"http://127.0.0.1:{args.port}"
            with httpx.Client(base_url=base, trust_env=False, timeout=10) as c:
                for _ in range(120):
                    if proc.poll() is not None:
                        print("启动失败。请先安装依赖：python -m pip install -r requirements.txt", file=sys.stderr)
                        return 1
                    try:
                        c.get("/health")
                        break
                    except httpx.TransportError:
                        time.sleep(.25)
                c.post("/api/auth/bootstrap", json={"email": EMAIL, "password": PASSWORD}).raise_for_status()
                seed(Path(tmp) / "data" / "customers.db", AGENT_PEOPLE if model else ())
                if model:
                    prepare_agent(c, Path(tmp) / "data" / "customers.db")
                c.get("/admin/api/crm/desk").raise_for_status()
                seed_costs(Path(tmp) / "data" / "customers.db")
                c.post("/admin/api/ops/eval", json={}).raise_for_status()
                c.post("/admin/api/ops/backup", json={}).raise_for_status()
            tip = "售前助手已打开，目录和手册都是虚构的。" if model else "没有找到本地向量模型，售前助手没有打开，其他功能不受影响。"
            print(f"\n{tip}\n演示已启动：{base}\n邮箱 {EMAIL}\n密码 {PASSWORD}\n\n按 Ctrl+C 关闭，数据会一起清空。", flush=True)
            if not args.no_browser:
                import webbrowser
                webbrowser.open(base)
            return proc.wait()
        except KeyboardInterrupt:
            return 0
        finally:
            proc.terminate()
            proc.wait(10)
            bridge.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
