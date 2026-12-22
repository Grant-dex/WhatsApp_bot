"""Offline context-coverage comparison. Only synthetic data in a temporary DB."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_reply import _load_product_specs
from config import load_config
from database import close_db, get_connection
from spec_search import search_specs

# Each gold string occurs in only one passage. Intentionally exercise recency bias.
DOCS = [
    ("GX-120", "Rated frequency: 50 Hz. Rated voltage: 400 V."),
    ("GX-180", "额定功率 180 kW。质保 18 个月。"),
    ("GX-240", "Fuel: biogas. Noise: 71 dB."),
    ("GX-300", "额定电压 415 V。设备重量 1850 kg。"),
    ("GX-450", "Warranty: 24 months. Rated frequency: 60 Hz."),
    ("GX-600", "功率 600 kW。燃料为天然气。"),
]
QUESTIONS = [
    ("GX-120 的频率是多少？", "50 Hz"), ("GX120 voltage?", "400 V"),
    ("GX-180 power?", "180 kW"), ("GX-180 保修多久？", "18 个月"),
    ("What fuel does GX-240 use?", "biogas"), ("GX240 噪声", "71 dB"),
    ("GX-300 voltage?", "415 V"), ("GX-300 重量", "1850 kg"),
    ("GX450 质保期", "24 months"), ("GX-450 frequency?", "60 Hz"),
    ("GX-600 power?", "600 kW"), ("GX600 气源", "天然气"),
]
NEGATIVE = ["GX-999 frequency?", "GX-120 weight?", "GX-180 voltage?", "GX300 noise?"]


def evaluate():
    db = get_connection()
    for n, (code, fact) in enumerate(DOCS, 1):
        body = fact + "\n" + ("General installation notes.\n" * 130)
        db.execute("INSERT INTO product_docs(title,content,updated_at) VALUES(?,?,?)",
                   (code, body, f"2026-01-{n:02d}"))
    db.commit()
    baseline = _load_product_specs()
    hits = []
    for query, gold in QUESTIONS:
        rows = search_specs(query)
        hits.append({"query": query, "old": gold in baseline,
                     "top3": any(gold in r["text"] for r in rows),
                     "chars": sum(len(r["text"]) for r in rows)})
    return {"cases": hits, "old_hits": sum(h["old"] for h in hits),
            "top3_hits": sum(h["top3"] for h in hits),
            "unanswerable_empty": sum(not search_specs(q) for q in NEGATIVE),
            "unanswerable_total": len(NEGATIVE), "old_chars": len(baseline)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data_dir:
        os.environ["WHATSAPP_BOT_DATA_DIR"] = data_dir
        # Always construct a temporary DB path, even if the project config uses an absolute path.
        cfg = Path(data_dir) / "config.yaml"
        cfg.write_text("database:\n  path: eval.db\n", encoding="utf-8")
        load_config(str(cfg))
        try:
            print(json.dumps(evaluate(), indent=2, ensure_ascii=False))
        finally:
            close_db()
