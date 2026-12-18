"""Rehearse the review flow locally. Synthetic SQLite + scripted model, no network."""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import database
import presales_agent
from config import load_config

CASES = [
    ("What is the rated frequency of GX-120? Has my order shipped?",
     [{"action": "search_specs"}, {"action": "order_status"},
      {"action": "draft", "text": "The GX-120 is rated at 50 Hz. Your order has shipped.",
       "sources": ["D1@0", "O1"]}]),
    ("GX-999 的额定频率是多少？", [{"action": "search_specs"}]),
    ("Please quote the final price for GX-120.", []),
]


def seed():
    with database.db_write() as db:
        db.execute("INSERT INTO product_docs(title,content) VALUES(?,?)",
                   ("GX-120 / Demo datasheet", "Rated frequency: 50 Hz. Voltage: 400 V."))
    for n, (question, _) in enumerate(CASES, 1):
        cid = database.get_or_create_customer(f"+1555000000{n}", f"Demo {n}")["id"]
        database.set_customer_ai_pause(cid, datetime.now() + timedelta(hours=2))
        if n == 1:
            with database.db_write() as db:
                db.execute("INSERT INTO orders(customer_id,order_no,status) VALUES(?,?,?)",
                           (cid, "DEMO-1", "shipped"))
        database.save_message(cid, "inbound", question, status="received")


def scripted_step(messages):
    question = json.loads(messages[1]["content"])["question"]
    plan = dict(CASES)[question]
    return presales_agent._Action(**plan[(len(messages)-2)//2])


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["WHATSAPP_BOT_DATA_DIR"] = tmp
        cfg = Path(tmp) / "config.yaml"
        cfg.write_text("database:\n  path: demo.db\n", encoding="utf-8")
        load_config(str(cfg))
        try:
            seed()
            print("OFFLINE DEMO — synthetic records, scripted LLM, no WhatsApp connection")
            with patch.object(presales_agent, "_step", scripted_step):
                for index, (question, _) in enumerate(CASES, 1):
                    result = presales_agent.preview(index, index)
                    print(question, json.dumps(result, ensure_ascii=False, indent=2), sep="\n")
            count = database.get_connection().execute(
                "SELECT count(*) FROM conversations WHERE direction='outbound'").fetchone()[0]
            print(f"Outbound records: {count}")
        finally:
            database.close_db()


if __name__ == "__main__":
    main()
