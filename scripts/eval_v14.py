#!/usr/bin/env python3
"""V13 分级评测。改过规则后运行；没达到及格线时退出码为 1，CI 会拦下。

    python scripts/eval_v14.py              # 只测新规则，秒级，不联网
    python scripts/eval_v14.py --baseline   # 同时重测旧打分，更新 evals/baseline.json
"""
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402

tmp = tempfile.TemporaryDirectory()
config._config = config.Config(database=config.DatabaseConfig(path=str(Path(tmp.name) / "eval.db")))

import database as db  # noqa: E402
import ops  # noqa: E402


def old_scores() -> dict:
    """V8 的打分方式。把规则能识别的购买信号也喂给它，按它最有利的情况比较。"""
    from intent_analyzer import analyze_conversation_intent
    from scoring_engine import score_customer
    names, out = {"hot": "A", "warm": "B", "cold": "C", "dormant": "D"}, {}
    for n, case in enumerate(ops.load_cases()):
        cid = db.get_or_create_customer(f"1555{n:07}")["id"]
        now = datetime.now()
        with db.db_write() as w:
            for m in case["messages"]:
                w.execute("INSERT INTO conversations(customer_id,direction,content,status,sent_at) VALUES(?,?,?,?,?)",
                          (cid, m["dir"], m["text"], "received" if m["dir"] == "inbound" else "sent",
                           (now - timedelta(hours=m["hours_ago"])).isoformat()))
        signals = analyze_conversation_intent(cid)["buying_signals"]
        db.upsert_lead_score(cid, 0, "new", json.dumps({"active": signals}))
        got = names[score_customer(cid)["segment"]]
        r = out.setdefault(case["split"], {"total": 0, "right": 0})
        r["total"] += 1
        r["right"] += got == case["grade"]
    for r in out.values():
        r["accuracy"] = r["right"] / r["total"]
    return out


report = ops.run_grading()
for split, r in report["splits"].items():
    print(f"{split:8} 分级 {r['right']}/{r['total']} = {r['accuracy']:.1%}   需求识别 准确 {r['fact_precision']:.1%} 找全 {r['fact_recall']:.1%}")
for m in report["misses"]:
    print(f"  答错 {m['id']}：应为 {m['want']}，判为 {m['got']}（{m['score']} 分）{m['text'][:60]}")
if "--baseline" in sys.argv:
    baseline = {"engine": "V8 scoring_engine.score_customer", "measured": datetime.now().date().isoformat(), **old_scores()}
    ops.BASELINE.write_text(json.dumps(baseline, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("旧打分", {k: f"{v['right']}/{v['total']}" for k, v in baseline.items() if isinstance(v, dict)})
print("通过" if report["passed"] else "没有通过")
db.close_db()
sys.exit(0 if report["passed"] else 1)
